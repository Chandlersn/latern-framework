"""Inspect recorded proofs only. Never read, infer values, or re-run callbacks."""

from dataclasses import replace

from ..contracts import (Premise, PremiseFinding, PremisePath, PremiseReport,
                        frozen, origin_map)
from ..retention import stages


def _relation(steps, seeds, premise):
    if premise is None or not steps:
        return "unknown"
    classified = [step.principle.key for step in steps if premise.scope is None
                  or (step.field is not None and step.field.scope == premise.scope)]
    if any(k in premise.uses for k in classified):
        return "uses"
    if not seeds and len(classified) == len(steps) and all(k in premise.bypasses for k in classified):
        return "bypasses"
    return "unknown"


def _path(app, review, premise, roots, aliases):
    route = review.route
    steps = [step for key in route.rules for step in stages(app.rules[key])]
    gates = tuple(g for g, other in aliases.items()
                  if any(g in step.inputs or step.output in other for step in steps))
    relation = _relation(steps, route.seeds, premise)
    origins = tuple(dict.fromkeys(k for src in review.sources for k in roots.get(src, ())))
    unmapped = tuple(src for src in review.sources if src not in roots)
    return PremisePath(review.status, route.observations, tuple(s.key for s in steps),
                       tuple(s.principle.key for s in steps), review.sources, origins, unmapped,
                       relation, gates, review.missing, route.seeds)


def _pair(paths, left, right, possible):
    """First disjoint pair. Unknown origins can only support an uncertainty bound."""
    def labels(i):
        p = paths[i]
        if not p.sources or (p.unmapped and not possible):
            return ()
        return tuple(("doc", s) for s in p.sources) + tuple(("root", s) for s in p.origins)

    # Index right-hand paths by document and origin so one shared record
    # rules out every copy, without materializing a quadratic list of pairs.
    matching = {}
    candidates = 0
    for j in right:
        for key in labels(j):
            candidates |= 1 << j
            matching[key] = matching.get(key, 0) | (1 << j)
    for i in left:
        keys = labels(i)
        if not keys:
            continue
        available = candidates
        for key in keys:
            available &= ~matching.get(key, 0)
        if available:
            return i, (available & -available).bit_length() - 1
    return ()


def support(by_goal, task, *, possible, withhold=True, retained=None):
    """Reapply confirmation gates to the remaining paths until none can unlock."""
    allowed = {goal: tuple(i for i, p in enumerate(paths)
                           if p.status == "supported" and not p.seeds
                           and (retained is None or retained.issuperset(p.observations)) and
                           (not withhold or p.relation == "bypasses"
                            or (possible and p.relation == "unknown")))
               for goal, paths in by_goal.items()}
    waiting = set(task.confirm)
    while True:
        live = {g: tuple(i for i in indices if waiting.isdisjoint(by_goal[g][i].gates))
                for g, indices in allowed.items()}
        pairs = {g: _pair(by_goal[g], ids, ids, possible) for g, ids in live.items()}
        unlocked = {g for g in waiting if pairs[g]}
        if not unlocked:
            return live, pairs
        waiting.difference_update(unlocked)


def path_groups(app, task, audits, premise, roots):
    # Mirror the engine's confirmation gates, including aliases whose original
    # producer may no longer be present in the folded version.
    if (tuple(a.goal for a in audits) != task.goals
            or any(p.route.goal != a.goal or not app.rules.keys() >= set(p.route.rules)
                   or not app.axes.keys() >= set(p.route.observations)
                   for a in audits for p in a.paths)):
        raise ValueError("核查记录与任务或领域不一致")
    aliases = {g: app._aliases.get(g, frozenset()).difference(task.confirm) for g in task.confirm}
    return {a.goal: tuple(_path(app, p, premise, roots, aliases) for p in a.paths)
            for a in audits}


def cross_pair(paths, original, surviving):
    return _pair(paths, (i for i in original if paths[i].relation == "uses"), surviving, False)


def findings(task, groups):
    live, pairs = support(groups, task, possible=False)
    possible, possible_pairs = support(groups, task, possible=True)
    # Declared originals can collapse two document IDs into one. Even the
    # path using the premise must have been allowed through its own gates.
    original, _ = support(groups, task, possible=False, withhold=False)
    potential, _ = support(groups, task, possible=True, withhold=False)
    result = {}
    for goal, paths in groups.items():
        supported = tuple(i for i, p in enumerate(paths) if p.status == "supported")
        fresh = tuple(i for i in supported if not paths[i].seeds)
        uses = tuple(i for i in fresh if paths[i].relation == "uses")
        bypasses = tuple(i for i in fresh if paths[i].relation == "bypasses")
        common = None
        if bypasses:
            common = False
        elif supported and len(uses) == len(supported):
            common = True
        surviving = live[goal]
        if surviving and (goal not in task.confirm or pairs[goal]):
            status = "satisfied"
        elif (possible_pairs[goal] or (not surviving and possible[goal])
              or len(fresh) != len(supported)):
            status = "unknown"
        elif surviving:
            status = "unconfirmed"
        else:
            status = "unsupported"

        # A witness must still be usable when the premise is withdrawn.
        cross = cross_pair(paths, original[goal], surviving)
        check = bool(cross)
        if not cross:
            maybe_uses = (i for i in potential[goal] if paths[i].relation != "bypasses")
            if _pair(paths, maybe_uses, possible[goal], True) or len(fresh) != len(supported):
                check = None
        gated = tuple(i for i in bypasses if i not in surviving)
        result[goal] = PremiseFinding(status, common, paths, surviving, pairs[goal], cross,
                                      check, gated)
    return frozen(result)


def unknown_observations(result):
    return tuple(k for cycle in result.cycles for k, obs in cycle.observed.items()
                 if obs.status == "unknown")


def diagnose(app, task, audits, premise, origins, unknown, *, compact=None, dormant=()):
    if not isinstance(premise, Premise):
        raise TypeError("需要 Premise 前提声明")
    roots = task.origins if origins is None else origin_map(origins)
    before = findings(task, path_groups(app, task, audits, premise, roots))
    seen = set(unknown)
    missing = {k for a in audits for p in a.paths for k in p.missing}
    available = {k for a in audits for p in a.paths for k in p.route.observations
                 if k not in p.missing}
    report = PremiseReport(premise, app.version, task, before,
                           unavailable=tuple(k for k in app.axes if k in missing and k in seen),
                           unread=tuple(k for k in app.axes if k in missing and k not in seen))
    if compact is None:
        return report
    active, replay = compact
    after = findings(task, path_groups(active, task, replay.audit, premise, roots))
    lost = tuple(g for g in task.goals if before[g].cross_check and after[g].cross_check is False)
    lost_paths = tuple(g for g in task.goals
                       if before[g].surviving and after[g].status == "unsupported")
    lost_confirmations = tuple(g for g in task.confirm if before[g].status == "satisfied"
                               and after[g].status in ("unconfirmed", "unsupported"))
    return replace(report, after=after, lost_checks=lost, lost_bypasses=lost_paths,
                   lost_confirmations=lost_confirmations,
                   dormant=tuple(k for k in dormant if k in available))
