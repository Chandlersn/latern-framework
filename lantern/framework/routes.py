"""Evidence requirements, alternative derivations and source-level review."""

from functools import lru_cache
from itertools import combinations, product
from math import prod

from .contracts import GoalAudit, Route, RouteReview, source_roots


def routes_for(goals, axes, rules, limit, *, seeds=(), supplied=()):
    """List acyclic proofs. A truncated search cannot certify completeness."""
    by_output = {}
    for rule in rules:
        by_output.setdefault(rule.output, []).append(rule)
    work = 0

    class Full(Exception):
        pass

    @lru_cache(None)
    def expand(key, ancestors):
        nonlocal work
        if key in ancestors:
            return ()
        choices = {}
        if key in seeds:
            choices[Route(key, (), (), (key,), 0)] = None
            if not supplied:
                return tuple(choices)
        if key in axes and (key not in seeds or key in supplied):
            choices[Route(key, (key,), (), (), axes[key].cost)] = None
        for rule in by_output.get(key, ()):
            work += 1
            if work > limit:
                raise Full
            slots = [expand(k, ancestors | {key}) for k in rule.inputs]
            for parents in product(*slots):
                work += 1
                if work > limit:
                    raise Full
                raw = tuple(dict.fromkeys(k for p in parents for k in p.observations))
                # An old value is sufficient unless there is new material
                # capable of challenging it without opening unrelated sources.
                if key in seeds and (not raw or not set(raw).issubset(supplied)):
                    continue
                cached = tuple(dict.fromkeys(k for p in parents for k in p.seeds))
                steps = tuple(dict.fromkeys(k for p in parents for k in p.rules)) + (rule.key,)
                choices[Route(key, raw, steps, cached, sum(axes[k].cost for k in raw))] = None
        return tuple(choices)

    try:
        return tuple(p for goal in goals for p in expand(goal, frozenset())), True
    except Full:
        return (), False


def audit_routes(task, routes, sources, unavailable, passed, blocked, conflicts=(), *,
                 held=(), supplied=None):
    """Track proof roots rather than counting repeated formulations as votes."""
    grouped = {key: [] for key in task.goals}
    for route in routes:
        absent = tuple(k for k in route.observations if k not in sources)
        denied = tuple(k for k in route.rules if k in blocked)
        origins = tuple(dict.fromkeys(sources[k] for k in route.observations if k in sources))
        if denied:
            state = "blocked"
        elif any(k in held for k in route.rules):
            state = "awaiting_confirmation"
        elif unavailable.intersection(absent) or (absent and supplied is not None
                                                  and supplied.isdisjoint(absent)):
            state = "unavailable"
        elif absent or not passed.issuperset(route.rules):
            state = "pending"
        else:
            state = "supported"
        grouped[route.goal].append(RouteReview(route, state, origins, absent, denied))
    audits = []
    for goal, paths in grouped.items():
        support = [i for i, p in enumerate(paths) if p.status == "supported"]
        fresh = [i for i in support if not paths[i].route.seeds and paths[i].sources]
        # Keep the original source names for audit, but compare their roots.
        # Distinct document names may refer to the same original material.
        roots = {i: source_roots(paths[i].sources, task.origins) for i in fresh}
        pair = next(((i, j) for i, j in combinations(fresh, 2)
                     if roots[i].isdisjoint(roots[j])), ())
        if goal in conflicts:
            kind = "conflict"
        elif pair:
            kind = "disjoint_sources"
        elif len(fresh) > 1:
            kind = "shared_sources"
        elif fresh:
            kind = "one_path"
        elif support:
            kind = "from_memory"
        elif any(p.status == "awaiting_confirmation" for p in paths):
            kind = "awaiting_confirmation"
        else:
            kind = "unsupported"
        audits.append(GoalAudit(goal, kind, tuple(paths), pair))
    return tuple(audits)


def outstanding(audits, task, limits, supplied):
    """Under available-only review, never skip a check with data already on hand."""
    for audit in audits:
        supported = any(p.status == "supported" for p in audit.paths)
        confirmed = audit.goal not in task.confirm or audit.disjoint
        for path in audit.paths:
            if path.status != "pending":
                continue
            if (limits.review == "available" and supported and confirmed
                    and not set(path.missing).issubset(supplied)):
                continue
            yield path


def choose_paths(paths, task, axes, supplied, has_reader, remaining, limit, *, preferred=()):
    """Choose joint observations, charging a shared prerequisite only once."""
    goals = sorted(task.goals, key=lambda k: (k not in task.protected, -task.weights[k]))
    options = {k: [] for k in goals}
    for path in paths:
        options[path.route.goal].append(path)
    groups = [group for group in options.values() if group]

    def price(keys):
        return sum(axes[k].cost for k in keys)

    def rank_readings(missing):
        # An ordering hint never removes competing routes or relaxes the budget.
        cost = price(missing)
        absent = 0 if has_reader else len(missing-supplied)
        outside = price(missing.difference(preferred)) if preferred else 0
        return absent, remaining is not None and cost > remaining, outside, cost, len(missing)

    def score(batch):
        missing = {k for p in batch for k in p.missing}
        steps = {k for p in batch for k in p.route.rules}
        return (rank_readings(missing), len(steps),
                tuple((p.route.rules, p.route.observations) for p in batch))

    if prod(map(len, groups)) <= limit:
        best = min(product(*groups), key=score)
        cost = price({k for p in best for k in p.missing})
        if remaining is None or cost <= remaining:
            return tuple(p.route for p in best), cost, not preferred

    # Incomplete budgets or oversized products use a bounded greedy schedule.
    selected, shared = [], set()
    for candidates in groups:
        def rank(p):
            extra = set(p.missing)-shared
            return (rank_readings(extra), len(p.route.rules), p.route.rules, p.route.observations)

        path = min(candidates, key=rank)
        if remaining is not None:
            remaining -= price(set(path.missing)-shared)
        selected.append(path.route)
        shared.update(path.missing)
    return tuple(selected), price(shared), False
