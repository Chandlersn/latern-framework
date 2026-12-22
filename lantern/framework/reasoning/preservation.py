"""Bounded selection of observations that preserve declared premise checks."""

from dataclasses import dataclass
from itertools import combinations

from ..contracts import EvidenceQuestion, Exportable
from .premises import cross_pair, findings, path_groups, support, unknown_observations


@dataclass(frozen=True)
class PremiseGap:
    goal: str
    premise: str
    kind: str
    status: str
    questions: tuple[EvidenceQuestion, ...] = ()


@dataclass(frozen=True)
class Preservation(Exportable):
    """Compare structural costs on the same audited domain and evidence."""
    version: str
    baseline_axes: tuple[str, ...]
    baseline_cost: int
    baseline_optimal: bool
    axes: tuple[str, ...] | None
    cost: int | None
    evaluated: int
    optimal: bool
    gaps: tuple[PremiseGap, ...] = ()


def _groups(app, result):
    task = result.task
    return {spec: path_groups(app, task, result.audit, spec, task.origins)
            for spec in dict.fromkeys(req.premise for req in task.preserve)}


def _gaps(app, result, groups):
    task = result.task
    reports = {spec: findings(task, paths) for spec, paths in groups.items()}
    possible = {}
    seen = set(unknown_observations(result))
    for req in task.preserve:
        f = reports[req.premise][req.goal]
        if req.kind == "cross_check":
            met, unknown = f.cross_check, f.cross_check is None
        else:
            # A task may require two bypasses only for the preservation
            # decision, even when one path suffices for the original answer.
            if req.premise not in possible:
                _, possible[req.premise] = support(groups[req.premise], task, possible=True)
            met, unknown = bool(f.disjoint), bool(possible[req.premise][req.goal])
        if met and req.goal in result.answers:
            continue
        # Ask only for missing inputs to registered, applicable routes. An
        # absent provenance declaration cannot be fixed by rereading a value.
        roles = {"bypasses"}
        if req.kind == "cross_check":
            roles.add("uses")
            supported = {p.relation for p in f.paths if p.status == "supported"}
            if len(supported & roles) == 1:
                roles -= supported
        missing = {k for p in f.paths if p.status in ("unavailable", "pending")
                   and p.relation in roles for k in p.missing}
        questions = tuple(EvidenceQuestion(k, a.question, a.cost, "unknown" if k in seen else "unread")
                          for k, a in app.axes.items() if k in missing)
        yield PremiseGap(req.goal, req.premise.key, req.kind,
                         "unknown" if unknown else "missing", questions)


def gaps(app, result):
    """Always test the actual replay, even after a successful structural search."""
    return tuple(_gaps(app, result, _groups(app, result))) if result.task.preserve else ()


class _Question:
    def __init__(self, app, result):
        self.task = result.task
        self.answered = set(result.answers)
        self.confirmed = {a.goal for a in result.audit if a.disjoint and a.goal in self.answered}
        self.raw = path_groups(app, self.task, result.audit, None, self.task.origins)
        self.groups = _groups(app, result)
        self.gaps = tuple(_gaps(app, result, self.groups))

    def accepts(self, keys):
        # Honor known copies even for optional corroboration. The stricter
        # premise check below also requires every original to be declared.
        live, pairs = support(self.raw, self.task, possible=True, withhold=False, retained=keys)
        if any(not live[g] for g in self.answered) or any(not pairs[g] for g in self.confirmed):
            return False
        for spec, paths in self.groups.items():
            survivors, pairs = support(paths, self.task, possible=False, retained=keys)
            original, _ = support(paths, self.task, possible=False, withhold=False, retained=keys)
            for req in self.task.preserve:
                if req.premise != spec:
                    continue
                g = req.goal
                if req.kind == "confirmation":
                    if not pairs[g]:
                        return False
                elif not cross_pair(paths[g], original[g], survivors[g]):
                    return False
        return True


def select_observations(app, results, baseline, baseline_optimal, limit):
    """Search one shared observation union. Never limit a goal to two proofs."""
    questions = tuple(_Question(app, result) for result in results)
    missing = tuple(gap for question in questions for gap in question.gaps)
    used = {k for result in results for a in result.audit if a.goal in result.answers
            for p in a.paths if p.status == "supported" and not p.route.seeds
            for k in p.route.observations}
    axes = tuple(k for k in app.axes if k in used)
    default = tuple(k for k in axes if k in baseline)
    work = 0

    def cost(keys):
        return sum(app.axes[k].cost for k in keys)

    def outcome(keys, exact):
        return Preservation(app.version, default, cost(default), baseline_optimal, keys,
                            cost(keys) if keys is not None else None, work, exact, missing)

    if missing:
        return outcome(None, False)

    # The full supported set is a verified fallback, including when a tiny
    # budget cannot even compare all pairs. No skipped subset certifies a win.
    best = axes

    def accepts(keys):
        nonlocal work
        work += 1
        retained = frozenset(keys)
        return all(q.accepts(retained) for q in questions)

    default_works = accepts(default)
    if default_works:
        best = default
        if baseline_optimal:
            return outcome(best, True)

    # With fixed evidence, removing routes cannot create a witness. If all
    # other observations together fail a check, this axis is indispensable.
    # Test each removal against the FULL set, never a previously pruned one.
    required = set()
    for k in sorted(reversed(axes), key=lambda x: -app.axes[x].cost):
        trial = tuple(x for x in axes if x != k)
        if trial == default:
            valid = default_works
        else:
            if work >= limit:
                return outcome(best, False)
            valid = accepts(trial)
        if not valid:
            required.add(k)
        elif (len(trial), cost(trial)) < (len(best), cost(best)):
            best = trial

    # Each requirement needs two disjoint material sources. At least two
    # observations are necessary. Complete the first feasible size for cost.
    optional = tuple(k for k in axes if k not in required)
    # All single omissions and the full set are already accounted for.
    for size in range(max(2, len(required)), min(len(best)+1, len(axes)-1)):
        for extra in combinations(optional, size-len(required)):
            selected = required.union(extra)
            keys = tuple(k for k in axes if k in selected)
            if keys == default:
                continue
            if work >= limit:
                return outcome(best, False)
            if accepts(keys) and (size, cost(keys)) < (len(best), cost(best)):
                best = keys
        if len(best) == size:
            break
    return outcome(best, True)
