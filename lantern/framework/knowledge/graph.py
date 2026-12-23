"""Human-reviewed CLIS data. Only host bindings can supply executable code."""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import TYPE_CHECKING, Mapping

from ..agents.state_store import JsonStateStore
from ..contracts import (
    Exportable, Rule, Step, Value, fingerprint, frozen, name, names, origin_map, scalar, source_roots,
)

if TYPE_CHECKING:
    from .projection import Assessment


QUESTIONS = frozen({
    "推演": "哪一步前提会改变结论？能找到反例吗？",
    "对立": "参照系是什么？互补是否被误读成互斥？",
    "回环": "输出通过什么反馈改变了下一轮输入？",
    "包含": "是否以局部代替整体，或混淆了类与实例？",
    "映射": "表示丢失了哪些原型中的区别？",
    "转化": "改变状态需要什么条件、阈值和代价？",
    "协同": "各项手段仍在服务共同目标吗？",
})


def _confidence(value):
    if type(value) not in (int, float) or not 0 <= value <= 1:
        raise ValueError("confidence must be a finite number in [0, 1]")


@dataclass(frozen=True)
class Concept(Exportable):
    key: str
    name: str
    definition: str
    source: str
    confidence: float
    aliases: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()

    def __post_init__(self):
        for text in (self.key, self.name, self.definition, self.source):
            name(text)
        _confidence(self.confidence)
        object.__setattr__(self, "aliases", names(self.aliases))
        object.__setattr__(self, "tags", names(self.tags))


@dataclass(frozen=True)
class Edge(Exportable):
    key: str
    start: str
    end: str
    kind: str
    explanation: str
    context: str
    operation: str
    transfer: str
    boundary: str
    verification: str
    source: str
    confidence: float
    rule: str | None = None

    def __post_init__(self):
        for text in (self.key, self.start, self.end, self.kind, self.explanation,
                     self.context, self.operation, self.transfer, self.boundary,
                     self.verification, self.source):
            name(text)
        if self.start == self.end:
            raise ValueError("a relation needs two distinct concept positions")
        _confidence(self.confidence)
        if self.rule is not None:
            name(self.rule)


@dataclass(frozen=True)
class Binding:
    """A host-owned Rule, authorized for one kind and one scope."""
    context: str
    kind: str
    rule: Rule
    pure: bool = False

    def __post_init__(self):
        name(self.context)
        name(self.kind)
        if not isinstance(self.rule, Rule):
            raise TypeError("expected a registered Lantern Rule")
        if type(self.pure) is not bool:
            raise TypeError("pure must be a boolean")


@dataclass(frozen=True)
class DirectCheck(Exportable):
    """A host-reported exercise of a relation that has no executable rule."""
    graph_digest: str
    edge_ref: str
    subject: str
    action: str
    expected: Value
    actual: Value
    source: str
    conclusion: str

    def __post_init__(self):
        for text in (self.graph_digest, self.edge_ref, self.subject, self.action,
                     self.source, self.conclusion):
            name(text)
        scalar(self.expected)
        scalar(self.actual)
        if type(self.expected) is not type(self.actual):
            raise ValueError("incomparable observations")


@dataclass(frozen=True)
class Change(Exportable):
    """A detached, immutable review sheet. It cannot grant its own approval."""
    version: int
    parent: str | None
    nodes: tuple[Concept, ...]
    edges: tuple[Edge, ...]
    questions: Mapping[str, str]
    bindings: tuple[Step, ...]
    previous: Edge | None
    feedback: Assessment | DirectCheck | None
    revision_sources: tuple[str, ...] = ()
    pure_rules: tuple[str, ...] = ()

    @property
    def digest(self):
        return fingerprint(self)


@dataclass(frozen=True)
class Confirmation(Exportable):
    """Receipt returned by a trusted human review channel, never by a model."""
    reviewer: str
    digest: str

    def __post_init__(self):
        name(self.reviewer)
        name(self.digest)


@dataclass(frozen=True)
class Revision(Exportable):
    change: Change
    confirmation: Confirmation

    @property
    def correction(self):
        """Only a confirmed revision may describe a change as already applied."""
        prior, feedback = self.change.previous, self.change.feedback
        if prior is None:
            return None
        current = self.change.edges[0]
        if isinstance(feedback, DirectCheck):
            expected, outcome = feedback.expected, feedback
        else:
            expected, outcome = feedback.predicted, feedback.behavior
        fields = (("kind", "关系类型"), ("explanation", "说明"), ("context", "适用情境"),
                  ("operation", "操作"), ("transfer", "迁移方式"), ("boundary", "边界"),
                  ("verification", "验算方法"), ("source", "来源"), ("confidence", "置信度"),
                  ("rule", "绑定规则"))
        def describe(value):
            return "未绑定" if value is None else str(value)

        changes = "，".join(
            f"{label}由「{describe(getattr(prior, key))}」改为「{describe(getattr(current, key))}」"
            for key, label in fields if getattr(prior, key) != getattr(current, key)
        )
        return (f"原先依据「{prior.explanation}」预期为 {expected}，"
                f"「{outcome.source}」记录的结果为 {outcome.actual}。"
                f"经复核，{changes}。下次遇到「{current.context}」时，先{current.operation}。")


@dataclass(frozen=True)
class ReviewedEdge(Exportable):
    edge: Edge
    version: int
    reviewer: str
    revision_sources: tuple[str, ...] = ()

    @property
    def ref(self):
        return f"{self.edge.key}@{self.version}"


class CLISGraph:
    """One local review authority. No imports of self-asserted approval flags."""

    def __init__(self, *, review=None, bindings=(), extra_questions=None):
        if review is not None and not callable(review):
            raise TypeError("review must be a trusted callback")
        self._review = review
        questions = dict(QUESTIONS)
        for kind, question in (extra_questions or {}).items():
            if name(kind) in questions:
                raise ValueError("cannot redefine a CLIS relation")
            questions[kind] = name(question)
        self._questions = frozen(questions)
        registry = {}
        for item in bindings:
            if not isinstance(item, Binding) or item.kind not in questions:
                raise ValueError("invalid CLIS binding")
            if item.rule.key in registry:
                raise ValueError("duplicate CLIS rule key")
            registry[item.rule.key] = item
        self._bindings = frozen(registry)
        self._history = ()
        self._nodes = {}
        self._edges = {}

    @property
    def history(self):
        return self._history

    @property
    def version(self):
        return len(self._history)

    @property
    def digest(self):
        return fingerprint(self._history[-1]) if self._history else None

    @property
    def nodes(self):
        return frozen(self._nodes)

    def edges(self, *, node=None, kind=None, context=None):
        return tuple(item for item in self._edges.values()
                     if (node is None or node in (item.edge.start, item.edge.end))
                     and (kind is None or kind == item.edge.kind)
                     and (context is None or context == item.edge.context))

    def versions(self, key):
        return tuple(ReviewedEdge(edge, record.change.version, record.confirmation.reviewer,
                                  record.change.revision_sources)
                     for record in self._history for edge in record.change.edges
                     if edge.key == key)

    def questions(self, **filters):
        """All selected relations can guide observation, even without a Rule."""
        return {item.ref: (self._questions[item.edge.kind], item.edge.operation,
                           item.edge.boundary, item.edge.verification)
                for item in self.edges(**filters)}

    def plan(self, request, *, context, sources=None, origins=None):
        """Compare candidate dependencies before reading any materials."""
        from .planning import plan_axes

        return plan_axes(self, request, context=context, sources=sources, origins=origins)

    def project(self, request, *, context, plugin=None, reader=None, model=None, plan=None,
                adaptive=False, stopping=None):
        from .projection import CLISProjection

        return CLISProjection(self, request, context=context, plugin=plugin, reader=reader, model=model,
                              plan=plan, adaptive=adaptive, stopping=stopping)

    def _binding(self, edge, keys):
        binding = self._bindings.get(edge.rule)
        if not binding or (binding.kind, binding.context) != (edge.kind, edge.context):
            raise ValueError("edge has no registered rule in this context and kind")
        rule = binding.rule
        if (edge.start not in rule.inputs or rule.output != edge.end
                or not keys.issuperset(rule.inputs)):
            raise ValueError("rule inputs or output do not match the reviewed concepts")
        return rule

    def _prepare(self, nodes, edges, previous=None, feedback=None, revision_sources=()):
        nodes, edges = tuple(nodes), tuple(edges)
        if not edges or not all(type(e) is Edge for e in edges):
            raise ValueError("a change needs explicit CLIS edges")
        if not all(type(n) is Concept for n in nodes):
            raise TypeError("expected concept drafts")
        fresh = set(names(n.key for n in nodes))
        if fresh.intersection(self._nodes):
            raise ValueError("concept already registered")
        identifiers = names(e.key for e in edges)
        if previous is None and set(identifiers).intersection(self._edges):
            raise ValueError("use a reviewed behavioral correction for an existing edge")
        endpoints = {k for e in edges for k in (e.start, e.end)}
        keys = fresh.union(self._nodes)
        if not fresh <= endpoints <= keys:
            raise ValueError("unknown endpoint or isolated concept")
        prompts, steps = {}, []
        for edge in edges:
            if edge.kind not in self._questions:
                raise ValueError("unregistered CLIS relation type")
            prompts[edge.kind] = self._questions[edge.kind]
            if edge.rule is not None:
                steps.append(Step.from_rule(self._binding(edge, keys)))
        pure = tuple(sorted({s.rule for s in steps if self._bindings[s.rule].pure}))
        return Change(self.version + 1, self.digest, nodes, edges, frozen(prompts),
                      tuple(steps), previous, feedback, revision_sources, pure)

    def preview(self, *, nodes=(), edges):
        return self._prepare(nodes, edges)

    def add(self, *, nodes=(), edges):
        return self._confirm(self.preview(nodes=nodes, edges=edges))

    def correct_observation(self, replacement, check, *, origins=None):
        """Submit a direct countercheck without claiming a Lantern prediction."""
        if type(check) is not DirectCheck:
            raise TypeError("a direct observation is required")
        return self._correct(replacement, check, origins=origins)

    def _correct(self, replacement, feedback, *, origins=None):
        if feedback.graph_digest != self.digest:
            raise ValueError("stale graph revision, repeat the projection")
        if type(replacement) is not Edge:
            raise TypeError("expected an edge draft")
        current = self._edges.get(replacement.key)
        reviewed = (feedback.edge_ref,) if type(feedback) is DirectCheck else feedback.used
        if current is None or current.ref not in reviewed:
            raise ValueError("correction must target an edge in the reviewed evidence")
        prior = current.edge
        if (prior.start, prior.end) != (replacement.start, replacement.end) or prior == replacement:
            raise ValueError("change the relation while preserving its endpoints")
        if type(feedback) is DirectCheck:
            if prior.rule is not None:
                raise ValueError("direct checks require a current, non-executable relation")
            roots = origin_map({} if origins is None else origins)
            source = feedback.source
            originals = source_roots((source,), roots)
            if source_roots((prior.source, *current.revision_sources), roots) & originals:
                raise ValueError("a separate source is required")
        else:
            source, originals = feedback.behavior.source, feedback.behavior_sources
        # A record used to revise this edge cannot independently validate later versions.
        sources = tuple(sorted({*current.revision_sources, source, *originals}))
        return self._confirm(self._prepare((), (replacement,), prior, feedback, sources))

    def _confirm(self, change):
        digest = change.digest
        receipt = self._review(change) if self._review is not None else None
        if type(receipt) is not Confirmation or receipt.digest != digest:
            raise PermissionError("explicit human confirmation of this change is required")
        if change.parent != self.digest or digest != change.digest:
            raise ValueError("review no longer matches the graph or the change")
        revision = Revision(change, receipt)
        self._nodes.update((n.key, n) for n in change.nodes)
        for edge in change.edges:
            self._edges[edge.key] = ReviewedEdge(edge, change.version, receipt.reviewer,
                                                 change.revision_sources)
        self._history += (revision,)
        return revision

    def save(self, store, key):
        """Save a read-only audit archive. An archive is not an approval channel."""
        if not isinstance(store, JsonStateStore):
            raise TypeError("expected a JsonStateStore")
        # Keep the signed-off records intact. Readable summaries are derived views.
        corrections = [{"version": entry.change.version, "edge": entry.change.previous.key,
                        "text": entry.correction}
                       for entry in self.history if entry.change.previous is not None]
        return store.save(key, {"format": "lantern.clis.v1", "digest": self.digest,
                                "history": [entry.to_dict() for entry in self.history],
                                "corrections": corrections})

    def to_dot(self):
        """Escape all labels as quoted DOT strings. Internal IDs are synthetic."""
        ids = {key: f"n{i}" for i, key in enumerate(self._nodes)}
        lines = ["digraph CLIS {"]
        for key, node in self._nodes.items():
            lines.append(f"  {ids[key]} [label={json.dumps(node.name, ensure_ascii=False)}];")
        for item in self.edges():
            edge = item.edge
            label = json.dumps(f"{edge.kind} · {item.ref} · {edge.confidence:g}", ensure_ascii=False)
            lines.append(f"  {ids[edge.start]} -> {ids[edge.end]} [label={label}];")
        return "\n".join([*lines, "}"])
