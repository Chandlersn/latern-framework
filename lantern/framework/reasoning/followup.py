"""Choose questions from actual unavailable routes without reading or accepting anything."""

from dataclasses import dataclass
from itertools import combinations

from ..contracts import EvidenceQuestion, FollowUp, source_roots


@dataclass(frozen=True)
class _Branch:
    trial: int
    answered: frozenset[str]
    routes: dict[str, tuple[frozenset[str], ...]]


def capture(trial, result):
    """Keep only observation names. A discarded branch may contain a useful question."""
    routes = {}
    for audit in result.audit:
        if audit.goal not in result.missing or not any(p.status == "unavailable" for p in audit.paths):
            continue
        states = ("unavailable", "supported") if audit.goal in result.task.confirm else ("unavailable",)
        routes[audit.goal] = tuple(dict.fromkeys(
            frozenset(p.route.observations) for p in audit.paths if p.status in states))
    return _Branch(trial, frozenset(result.answers), routes) if routes else None


def _path(history, index):
    parents = {t.version: i for i, t in enumerate(history)}
    path = []
    while index:
        path.append(index)
        index = parents[history[index].parent]
    return tuple(reversed(path))


def premise_questions(history, trial, gaps):
    """Missing inputs are leads, not a promise of sufficient corroboration."""
    questions, goals = {}, {}
    for gap in gaps:
        for q in gap.questions:
            questions[q.key] = q
            goals[gap.goal] = None
    if questions:
        return FollowUp(trial, _path(history, trial), tuple(goals), tuple(questions.values()),
                        sum(q.cost for q in questions.values()), False)


def _proofs(routes, confirm, sources):
    if not confirm:
        yield from routes
        return
    # Missing sources may later turn out to be shared. Already shared inputs
    # or origins cannot become independent merely by adding another reading.
    for left, right in combinations(routes, 2):
        roots = {root for k in left if k in sources for root in sources[k]}
        if left.isdisjoint(right) and roots.isdisjoint(
                root for k in right if k in sources for root in sources[k]):
            yield left | right
        else:
            yield None  # Rejected pairs also consume the comparison budget.


def _unions(branch, priority, confirm, sources, route_limit, remaining):
    """Group compatible proofs by the set of observations they still need."""
    plans = {frozenset(): frozenset()}
    options = {}
    complete = True
    for goal in priority:
        if goal not in branch.routes:
            continue
        needs = options[goal] = set()
        previous = tuple(plans.items())
        proofs = _proofs(branch.routes[goal], goal in confirm, sources)
        for i, proof in enumerate(proofs):
            if i >= route_limit:
                complete = False
                break
            if not proof:
                continue
            missing = proof.difference(sources)
            if not missing or missing in needs:
                continue
            if not remaining:
                return plans, options, 0, False
            needs.add(missing)
            for keys, gains in previous:
                if not remaining:
                    return plans, options, 0, False
                remaining -= 1
                merged = keys | missing
                plans[merged] = plans.get(merged, frozenset()) | gains | {goal}
    return plans, options, remaining, complete


def recommend(trials, current, result):
    """Compare unions within each version. Never pool mutually exclusive branches."""
    task, limits = trials.task, trials.remaining
    axes = dict(trials.root.axes)
    axes.update((a.key, a) for a in trials.bindings.bound.values())
    sources = {k: task.subject for k, v in trials.facts.items() if v is not None}
    sources.update((k, v.source) for k, v in trials.evidence.items() if v.status == "known")
    sources = {k: source_roots((src,), task.origins) for k, src in sources.items()}
    priority = sorted(result.missing, key=lambda g: (g not in task.protected, -task.weights[g]))
    winner = None
    remaining = limits.search_limit
    complete = True

    def coverage(goals):
        return -len(goals.intersection(task.protected)), -sum(task.weights[g] for g in goals)

    for branch in trials.branches:
        if not branch.answered.issuperset(result.answers):
            continue
        plans, options, remaining, done = _unions(
            branch, priority, task.confirm, sources, limits.route_limit, remaining)
        complete = complete and done
        for keys, goals in plans.items():
            if not keys:
                continue
            cost = sum(axes[k].cost for k in keys)
            rank = (*coverage(goals), len(keys), cost,
                    trials.history[branch.trial].version != current.version, branch.trial, sorted(keys))
            if winner is None or rank < winner[0]:
                winner = rank, branch.trial, keys, goals, cost, options
        if not remaining and not done:
            break

    if winner is None:
        return None
    _, trial, keys, goals, cost, options = winner

    def order(key):
        immediate = {g for g in goals if frozenset((key,)) in options[g]}
        shared = {g for g in goals if any(key in need and need <= keys for need in options[g])}
        return (*coverage(immediate), *coverage(shared), axes[key].cost, key)

    questions = tuple(EvidenceQuestion(k, axes[k].question, axes[k].cost,
                                       "unknown" if k in trials.evidence else "unread")
                      for k in sorted(keys, key=order))
    return FollowUp(trial, _path(trials.history, trial), tuple(g for g in task.goals if g in goals),
                    questions, cost, complete)
