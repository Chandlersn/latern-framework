"""Project a reviewed CLIS network through the existing Lantern plugin."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from ..contracts import Exportable, Value, fingerprint, name, origin_map, same, scalar, source_roots
from ..plugin import ProjectionPlugin
from .planning import CLISPlan, PlanComparison, _Replanner, compile_request
from .stopping import StopReview, _StopGuard


@dataclass(frozen=True)
class Behavior(Exportable):
    """An external outcome supplied by the host, tied to one prediction."""
    projection_id: str
    goal: str
    action: str
    actual: Value
    source: str

    def __post_init__(self):
        for text in (self.projection_id, self.goal, self.action, self.source):
            name(text)
        scalar(self.actual)


@dataclass(frozen=True)
class Inspection(Exportable):
    level: int
    conclusion: str
    action: str
    edges: tuple[str, ...]
    common_observations: tuple[str, ...] = ()
    common_sources: tuple[str, ...] = ()
    common_principles: tuple[str, ...] = ()


@dataclass(frozen=True)
class Assessment(Exportable):
    graph_digest: str
    subject: str
    revision: str
    context: str
    predicted: Value
    behavior: Behavior
    verdict: str
    evidence_refs: tuple[str, ...]
    input_sources: tuple[str, ...]
    behavior_sources: tuple[str, ...]
    paths: tuple[tuple[str, ...], ...]
    used: tuple[str, ...]
    omitted: tuple[str, ...]
    inspections: tuple[Inspection, ...]
    comparison: PlanComparison | None = field(default=None, metadata={"optional": True})
    stopping: StopReview | None = field(default=None, metadata={"optional": True})


def _inspect(supported, used, omitted, prompts, mismatch, depth, roots, principles):
    if not used:
        conclusion = "本次判断来自直接观察，没有已用的 CLIS 边。"
        action = "核对观察与行为结果的对象、时间和单位。"
    elif mismatch:
        conclusion = "行为结果与预测冲突，须复核整条路径的前提。"
        action = " ".join(f"{key} {prompts[key]}" for key in used)
    else:
        conclusion = "本次行为与预测一致，适用范围保持不变。"
        action = "用边界以外的对照检查是否会误用该关系。"
    if omitted:
        action += " 复核未用的相关边 " + "、".join(omitted) + "。"
    first = Inspection(1, conclusion, action, used)
    if depth == 1:
        return (first,)

    # Re-project the actual proof paths onto each edge. Removing an edge
    # breaks every recorded path iff it occurs in their intersection.
    necessary = tuple(key for key in used if all(key in p.route.rules for p in supported))
    if necessary:
        conclusion = "逐条移除这些边，都会中断全部已记录支持路径。"
        action = "分别核实这些边的输入和前提，寻找不依赖它们的独立验证。"
    else:
        conclusion = "没有一条边能单独中断全部已记录支持路径。"
        action = "对照各路径的原始来源，检查是否共享同一个错误前提。"
    # Distinct rules can still read the same observation or copies of one original.
    observations, sources, shared = (), (), ()
    if len(supported) > 1:
        observations = tuple(sorted(set.intersection(*(set(p.route.observations) for p in supported))))
        sources = tuple(sorted(frozenset.intersection(*(source_roots(p.sources, roots) for p in supported))))
        shared = tuple(sorted(set.intersection(*({principles[k] for k in p.route.rules} for p in supported))))
        if shared:
            conclusion += " 共同原理为 " + "、".join(shared) + "。"
            action += " 复核该原理的适用条件。"
        if observations:
            conclusion += " 共同读数为 " + "、".join(observations) + "。"
        if sources:
            conclusion += " 共同原件为 " + "、".join(sources) + "。"
            action += " 从共同原件以外另取证据。"
    second = Inspection(2, conclusion, action, necessary, observations, sources, shared)
    return first, second


class CLISProjection:
    """A single projection and at most one bounded, external outcome review."""

    def __init__(self, graph, request, *, context, plugin=None, reader=None, model=None,
                 plan=None, adaptive=False, stopping=None):
        axes, _, edges, rules, scope = compile_request(graph, request, context)
        if plan is not None and type(plan) is not CLISPlan:
            raise TypeError("expected a CLISPlan")
        if type(adaptive) is not bool:
            raise TypeError("adaptive must be a boolean")
        if adaptive and plan is None:
            raise ValueError("adaptive ordering requires a CLIS plan")
        self._graph = graph
        self._digest = graph.digest
        self._context = name(context)
        self._edges = {item.ref: item.edge for item in edges}
        self._revision_sources = {item.ref: item.revision_sources for item in edges}
        self._plan = plan
        self._principles = {r.key: r.principle.key for r in rules}
        options = {}
        version = fingerprint((request.version, self._digest, context))
        if plan is not None:
            options["preferred_axes"] = plan.preferred(scope)
            version = fingerprint((version, plan))
        if adaptive:
            adviser = _Replanner(plan, request, axes)
            options["reorder"] = adviser
            version = fingerprint((version, "adaptive-order-v1"))
        if stopping is not None:
            pure = {e.ref for e in edges if e.edge.rule and graph._bindings[e.edge.rule].pure}
            guard = _StopGuard(stopping, request, axes, rules, pure, options.get("preferred_axes", ()), plan)
            options["stop_guard"] = guard
            version = fingerprint((version, guard.digest))
        bound = replace(request, rules=rules, version=version)
        plugin = ProjectionPlugin() if plugin is None else plugin
        if not isinstance(plugin, ProjectionPlugin):
            raise TypeError("expected a ProjectionPlugin")
        self._response = plugin.project(bound, reader=reader, model=model, **options)
        self._stopping = None if stopping is None else guard.report(self._response.result)
        steps = tuple(adviser.steps) if adaptive else ()
        self._comparison = (None if plan is None else
                            plan._compare(self._response.result, self._principles, steps))
        self._projection_id = self._response.projection_id
        self._refs = {c["key"]: tuple(c["evidence_refs"]) for c in self._response.claims}
        self._assessment = None

    @property
    def response(self):
        return self._response

    @property
    def comparison(self):
        return self._comparison

    @property
    def stopping(self):
        return self._stopping

    def check(self, behavior, *, depth=2, origins=None):
        """Check one reported behavior. Neither inspection can issue approvals."""
        if type(depth) is not int or depth not in (1, 2):
            raise ValueError("CLIS inspection depth must be one or two")
        if self._assessment is not None:
            raise ValueError("this projection has already been inspected")
        if type(behavior) is not Behavior or behavior.projection_id != self._projection_id:
            raise ValueError("behavior must belong to this projection")
        result = self.response.result
        goal = behavior.goal
        if result.status != "resolved" or goal not in result.answers:
            raise ValueError("no resolved prediction for this goal")
        audit = next(a for a in result.audit if a.goal == goal)
        supported = tuple(p for p in audit.paths if p.status == "supported")
        if not supported:
            raise ValueError("missing supported projection path")
        paths = tuple(p.route.rules for p in supported)
        used = tuple(dict.fromkeys(key for path in paths for key in path))
        sources = {source for p in supported for source in p.sources}
        for key in used:
            edge = self._edges[key]
            sources.add(edge.source)
            sources.update(self._revision_sources[key])
            sources.add(self._graph._bindings[edge.rule].rule.principle.source)
        roots = origin_map({} if origins is None else origins)
        if self._plan is not None:
            prior = self._plan.origins
            if any(set(roots[k]) != set(prior[k]) for k in prior.keys() & roots.keys()):
                raise ValueError("origins contradict the CLIS plan")
            roots = origin_map({**prior, **roots})
        inputs = source_roots(sources, roots)
        external = source_roots((behavior.source,), roots)
        if inputs & external:
            raise ValueError("behavior needs a separate source from the prediction")
        predicted = result.answers[goal]
        if type(predicted) is not type(behavior.actual):
            raise ValueError("behavior and prediction must use the same value type")
        mismatch = not same(predicted, behavior.actual)
        related = {goal, *(k for p in supported for k in p.route.observations)}
        related.update(self._edges[k].end for k in used)
        omitted = tuple(key for key, edge in self._edges.items()
                        if key not in used and (edge.start in related or edge.end in related))
        prompts = {k: self._graph._questions[e.kind] + " " + e.verification
                   for k, e in self._edges.items()}
        inspections = _inspect(supported, used, omitted, prompts, mismatch, depth, roots, self._principles)
        pending = sorted({k for p in audit.paths if p.status == "pending" for k in p.missing})
        if pending and self.stopping is not None and self.stopping.stopped_early:
            first = inspections[0]
            note = " 在已声明范围内判断保持不变。如需更多支持证据，可补查 " + "、".join(pending) + "。"
            inspections = (replace(first, action=first.action + note), *inspections[1:])
        elif pending:
            first = inspections[0]
            follow_up = " 另有未核查的替代路径，补查 " + "、".join(pending) + "。"
            inspections = (replace(first, action=first.action + follow_up), *inspections[1:])
        self._assessment = Assessment(
            self._digest, result.task.subject, result.task.revision, self._context,
            predicted, behavior, "counterexample" if mismatch else "consistent",
            self._refs[goal], tuple(sorted(inputs)), tuple(sorted(external)), paths, used, omitted,
            inspections, self.comparison, self.stopping,
        )
        return self._assessment

    def correct(self, replacement):
        """Submit a proposed change. Human review is required again."""
        if self._assessment is None:
            raise ValueError("a behavioral assessment is required before correction")
        return self._graph._correct(replacement, self._assessment)
