"""Plan observations from the reviewed graph without looking at readings.

A plan preserves candidate support under one withdrawal at a time. It does
not certify applicability, agreement, truth, or the cost of a full audit.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from ..contracts import Exportable, fingerprint, frozen, name, origin_map, source_roots
from ..engine import Lantern
from ..plugin import ProjectionRequest


@dataclass(frozen=True)
class DependencyPath(Exportable):
    goal: str
    observations: tuple[str, ...]
    edges: tuple[str, ...]
    principles: tuple[str, ...]
    sources: tuple[str, ...]

    def dependencies(self):
        return frozenset((kind, key) for kind, keys in (
            ("observation", self.observations), ("edge", self.edges),
            ("principle", self.principles), ("source", self.sources),
        ) for key in keys)


@dataclass(frozen=True)
class Withdrawal(Exportable):
    kind: str
    key: str
    lost_goals: tuple[str, ...]


@dataclass(frozen=True)
class AxisChoice(Exportable):
    axes: tuple[str, ...]
    cost: int
    losses: tuple[Withdrawal, ...]
    worst_extra: int
    total_extra: int


@dataclass(frozen=True)
class PendingCheck(Exportable):
    goal: str
    missing: tuple[str, ...]
    edges: tuple[str, ...]


@dataclass(frozen=True)
class PlanComparison(Exportable):
    """Execution diagnostics. Only the projection result determines the answer."""
    status: str
    selected_cost: int
    spent: int
    read_order: tuple[str, ...]
    unread: tuple[str, ...]
    additional: tuple[str, ...]
    source_mismatches: tuple[str, ...]
    unsupported_goals: tuple[str, ...]
    pending_goals: tuple[str, ...]
    new_losses: tuple[Withdrawal, ...]
    replans: tuple[ReplanStep, ...] = field(default=(), metadata={"optional": True})
    pending_checks: tuple[PendingCheck, ...] = field(default=(), metadata={"optional": True})


def _withdrawals(losses):
    return tuple(Withdrawal(kind, key, tuple(sorted(lost)))
                 for (kind, key), lost in sorted(losses.items()))


@dataclass(frozen=True)
class CLISPlan(Exportable):
    status: str
    graph_digest: str
    scope: str
    context: str
    budget: int | None
    excluded_axes: tuple[str, ...]
    sources: Mapping[str, str]
    origins: Mapping[str, tuple[str, ...]]
    unmapped: tuple[str, ...]
    paths: tuple[DependencyPath, ...]
    full: AxisChoice | None
    baseline: AxisChoice | None
    preserving: AxisChoice | None
    selected: AxisChoice | None

    def preferred(self, scope):
        if self.scope != scope:
            raise ValueError("CLIS plan does not match this graph, request or quality gate")
        if self.status != "ready" or self.selected is None:
            raise ValueError("no complete CLIS plan within the current limits")
        return self.selected.axes

    def _compare(self, result, principles, replans=()):
        """Compare only actually supported paths, including unplanned detours."""
        choice = self.selected
        readings = {k: obs for cycle in result.cycles for k, obs in cycle.observed.items()}
        mismatches = tuple(sorted(
            k for k, obs in readings.items() if k in self.sources and obs.status == "known"
            and source_roots((obs.source,), self.origins) != source_roots((self.sources[k],), self.origins)
        ))
        planned = {(w.kind, w.key): w.lost_goals for w in choice.losses}
        unsupported, pending, extra = [], [], {}
        for audit in result.audit:
            pending.extend(PendingCheck(audit.goal, p.missing, p.route.rules)
                           for p in audit.paths if p.status == "pending")
            live = [p for p in audit.paths if p.status == "supported"]
            if not live:
                unsupported.append(audit.goal)
                continue
            sets = []
            for p in live:
                rule_ids = p.route.rules
                roots = () if self.unmapped else source_roots(p.sources, self.origins)
                path = DependencyPath(audit.goal, p.route.observations, rule_ids,
                                      tuple(principles[k] for k in rule_ids), tuple(roots))
                sets.append(path.dependencies())
            for dep in frozenset.intersection(*sets):
                if audit.goal not in planned.get(dep, ()):
                    extra.setdefault(dep, set()).add(audit.goal)
        return PlanComparison(result.status, choice.cost, result.spent, tuple(readings),
                              tuple(k for k in choice.axes if k not in readings),
                              tuple(k for k in readings if k not in choice.axes), mismatches,
                              tuple(unsupported), tuple(dict.fromkeys(p.goal for p in pending)),
                              _withdrawals(extra), replans, tuple(pending))


def compile_request(graph, request, context):
    """The dry plan and live execution must see exactly the same capabilities."""
    if not isinstance(request, ProjectionRequest):
        raise TypeError("expected a ProjectionRequest")
    if request.rules or request.capabilities or request.axis_keys or not request.axes:
        raise ValueError("CLIS requires explicit axes and supplies its own reviewed rules")
    keys = {axis.key for axis in request.axes}
    if not set(request.facts) <= keys:
        raise ValueError("facts must refer to explicit observation axes")
    if not keys.union(request.goals) <= graph.nodes.keys():
        raise ValueError("unreviewed axis or goal")
    edges = graph.edges(context=name(context))
    axes, excluded = request.select_axes()
    available = {axis.key for axis in axes}
    rules = {}
    while True:
        size = len(available)
        for item in edges:
            if item.edge.rule is None or item.ref in rules:
                continue
            rule = graph._bindings[item.edge.rule].rule
            if available.issuperset(rule.inputs):
                rules[item.ref] = replace(rule, key=item.ref)
                available.add(rule.output)
        if len(available) == size:
            break
    if not available.issuperset(request.goals):
        raise ValueError("no grounded CLIS route in this context")
    # Bind the question and capability scope, not document text or observed values.
    scope = fingerprint((graph.digest, context, request.task(), request.workspace, request.task_id,
                         request.material_version, request.version, axes, excluded,
                         tuple(sorted(request.facts)), request.limits))
    return axes, excluded, edges, tuple(rules.values()), scope


def _sources(request, sources):
    if sources is not None and not isinstance(sources, Mapping):
        raise TypeError("sources must map axis keys to observation sources")
    original = {name(k): name(v) for k, v in (sources or {}).items()}
    if not original.keys() <= {a.key for a in request.axes}:
        raise ValueError("source specified for an undeclared observation")
    # The execution engine attributes supplied facts to the task subject.
    for key in request.facts:
        if original.setdefault(key, request.subject) != request.subject:
            raise ValueError("supplied facts use the task subject as their source")
    return frozen(original)


def _unions(masks, limit):
    """All potentially minimal choices are unions of complete observation sets."""
    seen = {frozenset()}
    for mask in sorted(set(masks), key=lambda x: (len(x), sorted(x))):
        for prior in tuple(seen):
            seen.add(prior | mask)
            if len(seen) > limit:
                return None
    return seen


def _choices(paths, goals, costs, budget, limit, *, known=frozenset()):
    # For the same goal and observation set, all corresponding paths are
    # enabled together. Intersect their dependencies once before the search.
    groups = {goal: {} for goal in goals}
    for path in paths:
        group = groups[path.goal]
        # An acquired reading no longer costs money but remains a dependency.
        mask = frozenset(path.observations).difference(known)
        deps = path.dependencies()
        group[mask] = group.get(mask, deps) & deps

    def required(axes):
        result = {}
        for goal, group in groups.items():
            common = None
            for mask, deps in group.items():
                if mask <= axes:
                    common = deps if common is None else common & deps
                    if not common:
                        break
            if common is None:
                return None
            for dep in common:
                result.setdefault(dep, set()).add(goal)
        return result

    all_axes = frozenset(k for group in groups.values() for mask in group for k in mask)
    unavoidable = required(all_axes)

    def evaluate(axes, losses):
        extra = [len(lost - unavoidable.get(dep, set())) for dep, lost in losses.items()]
        return AxisChoice(tuple(sorted(axes)), sum(costs[k] for k in axes), _withdrawals(losses),
                          max(extra, default=0), sum(extra))

    full = evaluate(all_axes, unavoidable)
    unions = _unions((mask for group in groups.values() for mask in group), limit)
    if unions is None:
        return "search_limit", full, None, None, None

    def price(choice):
        return choice.cost, len(choice.axes), choice.axes

    def rank(choice):
        return choice.worst_extra, choice.total_extra, price(choice)

    baseline = preserving = selected = None
    for axes in unions:
        losses = required(axes)
        if losses is None:
            continue
        choice = evaluate(axes, losses)
        if baseline is None or price(choice) < price(baseline):
            baseline = choice
        if not choice.total_extra and (preserving is None or price(choice) < price(preserving)):
            preserving = choice
        if budget is None or choice.cost <= budget:
            if selected is None or rank(choice) < rank(selected):
                selected = choice
    status = "ready" if selected is not None else "insufficient_budget"
    return status, full, baseline, preserving, selected


@dataclass(frozen=True)
class RemainingPlan(Exportable):
    reachable: tuple[str, ...]
    unreachable: tuple[str, ...]
    status: str
    full: AxisChoice | None
    baseline: AxisChoice | None
    preserving: AxisChoice | None
    selected: AxisChoice | None
    unmapped: tuple[str, ...] = ()


def _replan(paths, goals, costs, budget, limit, *, known, unavailable, blocked, material=None, roots=None):
    """Optimize only additional observations, relative to the surviving graph."""
    live = tuple(p for p in paths if unavailable.isdisjoint(p.observations)
                 and blocked.isdisjoint(p.edges))
    unmapped = ()
    if material is not None:
        live, unmapped = _with_origins(live, material, roots)
    possible = {p.goal for p in live}
    reachable = tuple(g for g in goals if g in possible)
    unreachable = tuple(g for g in goals if g not in possible)
    if not reachable:
        return RemainingPlan((), unreachable, "unreachable", None, None, None, None)
    choices = _choices(live, reachable, costs, budget, limit, known=known)
    return RemainingPlan(reachable, unreachable, *choices, unmapped=unmapped)


@dataclass(frozen=True)
class ReplanStep(Exportable):
    after_cycle: int
    spent: int
    remaining: int | None
    known: tuple[str, ...]
    unavailable: tuple[str, ...]
    blocked: tuple[str, ...]
    changed_sources: tuple[str, ...]
    plan: RemainingPlan


class _Replanner:
    """One projection's read-order adviser and immutable decision snapshots."""

    def __init__(self, plan, request, axes):
        self.plan = plan
        self.goals = request.goals
        self.costs = {a.key: a.cost for a in axes}
        self.limit = request.limits.search_limit
        self.steps = []
        self._previous = (frozenset(), frozenset(), frozenset())

    def __call__(self, cycle, *, sources, unavailable, blocked, spent, remaining):
        roots = self.plan.origins
        expected = self.plan.sources
        changed = frozenset(k for k, source in sources.items() if k in expected
                            and source_roots((source,), roots) != source_roots((expected[k],), roots))
        trigger = (unavailable, blocked, changed)
        missing = self.steps[-1].plan.unmapped if self.steps else self.plan.unmapped
        completed = missing and sources.keys() >= set(missing)
        if trigger == self._previous and not completed:
            return None
        self._previous = trigger
        material = {**expected, **sources}
        remaining_plan = _replan(self.plan.paths, self.goals, self.costs, remaining, self.limit,
                                 known=sources.keys(), unavailable=unavailable, blocked=blocked,
                                 material=material, roots=roots)
        self.steps.append(ReplanStep(cycle, spent, remaining, tuple(sorted(sources)),
                                     tuple(sorted(unavailable)), tuple(sorted(blocked)),
                                     tuple(sorted(changed)), remaining_plan))
        # Clear the old hint if the remaining goals no longer fit. The normal
        # kernel still checks every pending path allowed by the original policy.
        return remaining_plan.selected.axes if remaining_plan.selected is not None else ()


def _with_origins(paths, material, roots):
    # Never reward a missing source for appearing independent of a known one.
    unmapped = tuple(sorted({k for p in paths for k in p.observations} - material.keys()))
    if unmapped:
        return tuple(replace(p, sources=()) for p in paths), unmapped

    def originals(path):
        return tuple(sorted(source_roots((material[k] for k in path.observations), roots)))

    return tuple(replace(p, sources=originals(p)) for p in paths), ()


def plan_axes(graph, request, *, context, sources=None, origins=None):
    axes, excluded, _, rules, scope = compile_request(graph, request, context)
    material = _sources(request, sources)
    roots = origin_map({} if origins is None else origins)
    app = Lantern(axes, rules, version=scope)
    plan = app.plan(request.task(), limits=request.limits)
    budget = request.limits.read_budget
    candidates = tuple(DependencyPath(p.goal, p.observations, p.rules,
                                      tuple(sorted({app.rules[k].principle.key for k in p.rules})), ())
                       for p in plan.routes)
    paths, unmapped = _with_origins(candidates, material, roots)
    if plan.complete:
        costs = {a.key: a.cost for a in axes}
        result = _choices(paths, request.goals, costs, budget, request.limits.search_limit)
    else:
        result = "route_limit", None, None, None, None
    status, full, baseline, preserving, selected = result
    return CLISPlan(status, graph.digest, scope, context, budget, excluded, material, roots,
                    unmapped, tuple(paths), full, baseline, preserving, selected)
