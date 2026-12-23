"""Domain-independent contracts. Model output is data, never an executable rule."""

import hashlib
import json
from dataclasses import dataclass, field, fields, is_dataclass
from math import isfinite
from types import MappingProxyType
from typing import Callable, Mapping

from ..core import Axis
from ..theory import Field, Principle


Value = str | int | float | bool
Values = Mapping[str, Value]


def name(key):
    if not isinstance(key, str) or not key.strip():
        raise ValueError("名称和说明不能为空")
    return key


def names(keys):
    if isinstance(keys, str):
        raise ValueError("请传入名称序列")
    result = tuple(name(k) for k in keys)
    if len(set(result)) != len(result):
        raise ValueError("名称不能重复")
    return result


def scalar(value):
    if type(value) in (int, bool) or (type(value) is float and isfinite(value)):
        return value
    if isinstance(value, str) and value.strip():
        return value
    raise ValueError("维度值应为非空文本、布尔值或有限数值")


def frozen(mapping):
    return MappingProxyType(dict(mapping))


def fingerprint(value):
    """Return a deterministic, non-reversible identity for public structure."""
    def normalize(item):
        if is_dataclass(item) and not isinstance(item, type):
            return {f.name: normalize(getattr(item, f.name))
                    for f in fields(item) if not f.metadata.get("private")}
        if isinstance(item, Mapping):
            return {str(k): normalize(v) for k, v in sorted(item.items(), key=lambda pair: str(pair[0]))}
        if isinstance(item, (tuple, list)):
            return [normalize(v) for v in item]
        if isinstance(item, (set, frozenset)):
            return sorted((normalize(v) for v in item), key=repr)
        if isinstance(item, (str, int, float, bool)) or item is None:
            return item
        if hasattr(item, "to_dict"):
            return normalize(item.to_dict())
        return repr(item)

    payload = json.dumps(normalize(value), ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def origin_map(mapping):
    """Normalize document IDs to their ultimate originals, including composite sources."""
    if not isinstance(mapping, Mapping):
        raise TypeError("origins 需要从材料编号映射到原始出处")
    roots = {}
    for source, values in mapping.items():
        ids = names((values,) if isinstance(values, str) else values)
        if not ids:
            raise ValueError("出处不明时请省略该材料编号")
        roots[name(source)] = ids
    for ids in tuple(roots.values()):
        for root in ids:
            if roots.setdefault(root, (root,)) != (root,):
                raise ValueError("请将转抄关系直接映射到最终原件")
    return frozen(roots)


def source_roots(sources, origins):
    """Compare declared originals, falling back to the material ID if unknown."""
    return frozenset(root for source in sources for root in origins.get(source, (source,)))


def scalar_key(value):
    """Rules can distinguish booleans, integers and the two signs of float zero."""
    return type(value), value.hex() if type(value) is float else value


def same(a, b):
    return scalar_key(a) == scalar_key(b)


def _plain(value):
    if is_dataclass(value):
        return {f.name: _plain(getattr(value, f.name)) for f in fields(value)
                if not f.metadata.get("private")
                and (not f.metadata.get("optional") or getattr(value, f.name))}
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return [_plain(v) for v in value]
    return value


class Exportable:
    def to_dict(self):
        """Plain JSON-compatible data. Never serialize executable callbacks."""
        return _plain(self)


@dataclass(frozen=True)
class Task:
    subject: str
    goals: tuple[str, ...]
    revision: str = "1"
    weights: Mapping[str, int] = field(default_factory=dict)
    protected: tuple[str, ...] = ()
    confirm: tuple[str, ...] = ()
    preserve: tuple["PremiseRequirement", ...] = field(default=(), metadata={"optional": True})
    origins: Mapping[str, str | tuple[str, ...]] = field(default_factory=dict, repr=False,
                                                         metadata={"private": True})

    def __post_init__(self):
        name(self.subject)
        name(self.revision)
        goals = names(self.goals)
        protected = names(self.protected)
        confirm = names(self.confirm)
        if not goals or not (set(protected) | set(self.weights) | set(confirm)).issubset(goals):
            raise ValueError("权重、必保项和交叉核实项都必须指向已指定的目标")
        if any(type(v) is not int or v < 1 for v in self.weights.values()):
            raise ValueError("目标权重应为正整数")
        preserve = tuple(self.preserve)
        definitions = {}
        for req in preserve:
            if not isinstance(req, PremiseRequirement) or req.goal not in goals:
                raise ValueError("前提核对要求必须指向任务目标")
            if definitions.setdefault(req.premise.key, req.premise) != req.premise:
                raise ValueError("同一任务内的前提标识只能有一种定义")
        object.__setattr__(self, "preserve", tuple(dict.fromkeys(preserve)))
        object.__setattr__(self, "origins", origin_map(self.origins))
        object.__setattr__(self, "goals", goals)
        object.__setattr__(self, "protected", protected)
        object.__setattr__(self, "confirm", confirm)
        object.__setattr__(self, "weights", frozen({k: self.weights.get(k, 1) for k in goals}))


@dataclass(frozen=True)
class Limits:
    rounds: int = 12
    read_budget: int | None = None
    checks: int = 256
    capacity: int | None = None
    loss: int = 0
    search_limit: int = 10000
    route_limit: int = 4096
    review: str = "all"
    proposal_policy: str = "propose"

    def __post_init__(self):
        if self.review not in ("all", "available"):
            raise ValueError("复核范围应为 all 或 available")
        if self.proposal_policy not in ("propose", "rank"):
            raise ValueError("提议策略应为 propose 或 rank")
        for k in ("rounds", "read_budget", "checks", "capacity", "loss", "search_limit", "route_limit"):
            v = getattr(self, k)
            if v is None and k in ("read_budget", "capacity"):
                continue
            if type(v) is not int or v < int(k in ("rounds", "search_limit", "route_limit")):
                raise ValueError(f"无效的运行限制 {k}")


@dataclass(frozen=True)
class Rule:
    """An approved operation on explicitly bound semantic input slots."""
    key: str
    inputs: tuple[str, ...]
    output: str
    question: str
    principle: Principle
    derive: Callable[[Values], Value | None]
    verify: Callable[[Values, Value], bool | None]
    applies: Callable[[Values], bool] = lambda _: True
    # A compiled expression can occur both as a named goal and as an operand.
    expression: str | None = None
    operator: str | None = None
    field: Field | None = None

    def __post_init__(self):
        for k in (self.key, self.output, self.question):
            name(k)
        if self.expression is not None:
            name(self.expression)
        if self.operator is not None:
            name(self.operator)
        if self.field is not None and not isinstance(self.field, Field):
            raise ValueError("输出类型必须说明角色、单位和所属对象")
        object.__setattr__(self, "inputs", names(self.inputs))
        if not self.inputs or self.output in self.inputs:
            raise ValueError("派生维度需要独立的输入")
        if not isinstance(self.principle, Principle):
            raise ValueError("每条规则都需要已登记的学科原理")
        if not all(callable(f) for f in (self.derive, self.verify, self.applies)):
            raise ValueError("规则必须提供可执行的适用条件、推导与核查方法")


@dataclass(frozen=True)
class Step:
    rule: str
    inputs: tuple[str, ...]
    output: str
    question: str
    principle: Principle
    operator: str | None = None
    field: Field | None = None

    @classmethod
    def from_rule(cls, rule):
        return cls(rule.key, rule.inputs, rule.output, rule.question, rule.principle,
                   rule.operator, rule.field)


@dataclass(frozen=True)
class Gap:
    goal: str
    field: Field
    reason: str


@dataclass(frozen=True)
class Route:
    goal: str
    observations: tuple[str, ...]
    rules: tuple[str, ...]
    seeds: tuple[str, ...]
    cost: int


@dataclass(frozen=True)
class RouteReview:
    route: Route
    status: str
    sources: tuple[str, ...]
    missing: tuple[str, ...]
    blocked: tuple[str, ...]


@dataclass(frozen=True)
class GoalAudit:
    goal: str
    status: str
    paths: tuple[RouteReview, ...]
    disjoint: tuple[int, ...] = ()


@dataclass(frozen=True)
class Premise(Exportable):
    """Explicit classifications by Principle.key, optionally limited to a field scope."""
    key: str
    statement: str
    uses: tuple[str, ...]
    bypasses: tuple[str, ...] = ()
    scope: str | None = None

    def __post_init__(self):
        name(self.key)
        name(self.statement)
        if self.scope is not None:
            name(self.scope)
        uses, bypasses = names(self.uses), names(self.bypasses)
        if not uses or not set(uses).isdisjoint(bypasses):
            raise ValueError("需登记依赖该前提的原理，且不能同时标为绕开")
        object.__setattr__(self, "uses", uses)
        object.__setattr__(self, "bypasses", bypasses)


@dataclass(frozen=True)
class PremiseRequirement:
    """Keep a cross-check, or two independent proofs after withholding the premise."""
    goal: str
    premise: Premise
    kind: str = "cross_check"

    def __post_init__(self):
        name(self.goal)
        if not isinstance(self.premise, Premise):
            raise TypeError("核对要求需要 Premise 声明")
        if self.kind not in ("cross_check", "confirmation"):
            raise ValueError("核对要求应为 cross_check 或 confirmation")


@dataclass(frozen=True)
class PremisePath:
    """One path in the original audit order, with folded steps expanded."""
    status: str
    observations: tuple[str, ...]
    rules: tuple[str, ...]
    principles: tuple[str, ...]
    sources: tuple[str, ...]
    origins: tuple[str, ...]
    unmapped: tuple[str, ...]
    relation: str
    gates: tuple[str, ...]
    missing: tuple[str, ...]
    seeds: tuple[str, ...]


@dataclass(frozen=True)
class PremiseFinding:
    """Structural support after withholding one premise, never a new answer."""
    status: str
    common: bool | None
    paths: tuple[PremisePath, ...]
    surviving: tuple[int, ...]
    disjoint: tuple[int, ...]
    cross_pair: tuple[int, ...]
    cross_check: bool | None
    gated: tuple[int, ...]


@dataclass(frozen=True)
class PremiseReport(Exportable):
    premise: Premise
    version: str
    task: Task
    before: Mapping[str, PremiseFinding]
    after: Mapping[str, PremiseFinding] | None = None
    lost_checks: tuple[str, ...] = ()
    lost_bypasses: tuple[str, ...] = ()
    lost_confirmations: tuple[str, ...] = ()
    dormant: tuple[str, ...] = ()
    unavailable: tuple[str, ...] = ()
    unread: tuple[str, ...] = ()


@dataclass(frozen=True)
class Plan(Exportable):
    version: str
    task: Task
    observations: tuple[Axis, ...]
    layers: tuple[tuple[Step, ...], ...]
    routes: tuple[Route, ...] = ()
    gaps: tuple[Gap, ...] = ()
    complete: bool = True


@dataclass(frozen=True)
class Observation:
    status: str
    value: Value | None = None
    source: str | None = None
    quote: str | None = None

    def __post_init__(self):
        if self.status not in ("known", "unknown", "conflict", "outside"):
            raise ValueError("未知观测状态")
        if self.status == "known":
            scalar(self.value)
        elif self.value is not None:
            raise ValueError("不确定的观测不能填入确定值")
        if self.status != "unknown":
            name(self.source)
        if self.quote is not None:
            name(self.quote)


@dataclass(frozen=True)
class Proposal:
    rule: str
    question: str
    prediction: str
    refutation: str

    def __post_init__(self):
        for v in (self.rule, self.question, self.prediction, self.refutation):
            name(v)


@dataclass(frozen=True)
class Review:
    proposal: Proposal
    inputs: tuple[str, ...]
    output: str
    principle: Principle
    status: str
    candidate: Value | None
    reused: bool = False


@dataclass(frozen=True)
class Memory(Exportable):
    """The only per-subject state the next run needs. No source or audit log."""
    version: str
    subject: str
    revision: str
    values: Values
    recipes: tuple[str, ...]

    def __post_init__(self):
        for v in (self.version, self.subject, self.revision):
            name(v)
        object.__setattr__(self, "values", frozen({name(k): scalar(v) for k, v in self.values.items()}))
        object.__setattr__(self, "recipes", names(self.recipes))


@dataclass(frozen=True)
class Selection:
    keys: tuple[str, ...]
    recipes: tuple[str, ...]
    missing: tuple[str, ...]
    score: int
    evaluated: int
    optimal: bool


@dataclass(frozen=True)
class Cycle:
    number: int
    observed: Mapping[str, Observation]
    projected: tuple[str, ...]
    intersections: tuple[str, ...]
    proposals: tuple[Proposal, ...]
    reviews: tuple[Review, ...]
    selection: Selection | None
    restored: tuple[str, ...]
    stop: str | None
    requested: tuple[Route, ...] = ()
    cross_checks: tuple[str, ...] = ()
    request_cost: int = 0
    request_optimal: bool = False
    reused: tuple[str, ...] = ()


@dataclass(frozen=True)
class Result(Exportable):
    status: str
    answers: Values
    missing: tuple[str, ...]
    needs: tuple[str, ...]
    memory: Memory | None
    cycles: tuple[Cycle, ...]
    spent: int
    conflict: tuple[str, ...] = ()
    audit: tuple[GoalAudit, ...] = ()
    gaps: tuple[Gap, ...] = ()
    version: str | None = None
    task: Task | None = None


@dataclass(frozen=True)
class Finding:
    goal: str
    reason: str
    gaps: tuple[Gap, ...] = ()
    missing: tuple[str, ...] = ()
    shared: tuple[str, ...] = ()
    blocked: tuple[str, ...] = ()


@dataclass(frozen=True)
class DimensionRequest:
    """A possible observation, without any assertion that it exists."""
    key: str
    field: Field
    question: str
    ordinal: int = 1


@dataclass(frozen=True)
class DimensionHypothesis:
    goal: str
    requests: tuple[DimensionRequest, ...]
    activate: tuple[str, ...]
    routes: tuple[Route, ...]
    steps: tuple[Step, ...]


@dataclass(frozen=True)
class Reflection(Exportable):
    version: str
    task: Task
    findings: tuple[Finding, ...]
    hypotheses: tuple[DimensionHypothesis, ...] = ()
    recommended: tuple[int, ...] = ()
    complete: bool = True
    optimal: bool = True
    route_limit: int = 4096
    alternatives: bool = False


@dataclass(frozen=True)
class Trial(Exportable):
    """One baseline or attempted change. Contains no observations or answers."""
    version: str
    parent: str | None
    hypothesis: DimensionHypothesis | None
    added: tuple[str, ...]
    status: str
    decision: str
    gained: tuple[str, ...]
    lost: tuple[str, ...]
    score: int
    spent: int
    checks: int
    reused: tuple[str, ...]
    conflict: tuple[str, ...]
    additional: tuple[DimensionHypothesis, ...] = ()
    retained: tuple[str, ...] | None = None
    retained_cost: int | None = None
    reused_checks: int = 0
    restore_checks: int = 0

    @property
    def hypotheses(self):
        return () if self.hypothesis is None else (self.hypothesis, *self.additional)


@dataclass(frozen=True)
class EvidenceQuestion:
    """A bound observation that is unknown or has not yet been read."""
    key: str
    question: str
    cost: int
    status: str


@dataclass(frozen=True)
class FollowUp(Exportable):
    """Conditional coverage in a single attempted version, never verified answers."""
    trial: int
    path: tuple[int, ...]
    goals: tuple[str, ...]
    questions: tuple[EvidenceQuestion, ...]
    cost: int
    complete: bool


@dataclass(frozen=True)
class Focus(Exportable):
    """Verified support for a question and changes since the last verified plan."""
    by_goal: Mapping[str, tuple[str, ...]]
    dormant_by_goal: Mapping[str, tuple[str, ...]]
    active: tuple[str, ...]
    dormant: tuple[str, ...]
    awakened: tuple[str, ...]
    slept: tuple[str, ...]
    read: tuple[str, ...]
    reused: tuple[str, ...]
    unknown: tuple[str, ...]


@dataclass(frozen=True)
class FrontierPoint:
    """Cumulative changes from the baseline and the trials needed to reach them."""
    trial: int
    answered: tuple[str, ...]
    protected: int
    score: int
    added: tuple[str, ...]
    cost: int
    activate: tuple[str, ...]
    path: tuple[int, ...] = ()
    retained: tuple[str, ...] | None = None
    retained_cost: int | None = None


@dataclass(frozen=True)
class Comparison(Exportable):
    status: str
    candidates: int
    attempted: int
    pruned: int
    answer_loss: int
    selected: int | None
    frontier: tuple[FrontierPoint, ...]
    optimal: bool
    observed: tuple[str, ...] = ()
    strategy: str = "joint"
    duplicates: int = 0
    # The best answer coverage, including versions that failed a premise check.
    reference: tuple[int, ...] = field(default=(), metadata={"optional": True})

    @property
    def selected_path(self):
        """History indices in adoption order. Empty on rollback or no extension."""
        return next((p.path for p in self.frontier if p.trial == self.selected), ())

    def point_for(self, answer_loss):
        """Preview another trade-off using verified scores only, without new calls."""
        if type(answer_loss) is not int or answer_loss < 0:
            raise ValueError("允许的答案权重损失必须是非负整数")
        if not self.frontier:
            return None
        peak = self.frontier[-1]
        protected, score = self.reference or (peak.protected, peak.score)
        return next((p for p in self.frontier if p.protected == protected
                     and p.score >= score-answer_loss), None)


_STOP_MARKERS = (
    ("limit", ("limit", "round_limit", "read_limit", "search_limit", "capacity")),
    ("insufficient", ("insufficient", "sparse", "no_grid", "no_pair", "no_candidate", "no_gain")),
    ("conflict", ("conflict", "inconsistent", "outside", "fragile")),
    ("unavailable", ("unavailable", "stale", "not_applicable", "already_reviewed")),
    ("pending", ("needs_", "pending", "unknown", "no_observation")),
)


def stop_reason(status):
    """Coarse, shared stopping semantics derived from a module's own status.

    The original status is preserved verbatim by SearchResult; this projection
    only lets callers compare stop reasons across modules without flattening
    each module's domain explanation.
    """
    if not isinstance(status, str) or not status:
        raise ValueError("status must be non-empty text")
    for reason, markers in _STOP_MARKERS:
        if any(marker in status for marker in markers):
            return reason
    return "settled"


@dataclass(frozen=True)
class SearchResult(Exportable):
    """A uniform projection over a module's search/result state.

    Domain fields stay in the source object; this carries only the shared
    stopping vocabulary plus the numbers callers need to compare modules.
    """

    status: str
    stop_reason: str
    domain: str
    candidates: int | None = None
    search_limit: int | None = None
    complete: bool | None = None
    executable: bool | None = None
    spent: int | None = None

    @classmethod
    def of(cls, value):
        """Project any supported module result. Returns None for other values."""
        from .evaluation.interaction import InteractionReport
        from .evaluation.conditions import ConditionReduction, ConditionPlan
        from .evaluation.budget import ReviewPlan
        if isinstance(value, InteractionReport):
            return cls(value.status, stop_reason(value.status), "interaction",
                       candidates=value.candidates, spent=value.spent,
                       executable=value.status in ("validated", "recursive", "reference_agreement"))
        if isinstance(value, ConditionReduction):
            return cls(value.status, stop_reason(value.status), "conditions",
                       candidates=value.candidates, search_limit=value.search_limit,
                       complete=value.tree_complete,
                       executable=value.status in ("ready", "validated"))
        if isinstance(value, ConditionPlan):
            return cls("complete" if value.complete else "search_limit",
                       stop_reason("search_limit" if not value.complete else "settled"),
                       "condition_plan", candidates=len(value.candidates),
                       complete=value.complete, spent=value.spent,
                       executable=bool(value.selected) and value.complete)
        if isinstance(value, ReviewPlan):
            status = "fallback" if value.fallback else "settled"
            return cls(status, stop_reason(value.fallback_reason or status), "review",
                       complete=not value.fallback,
                       executable=bool(value.selected))
        return None


@dataclass(frozen=True)
class PartitionIdentity(Exportable):
    """Provenance of one data partition used by a fitted/validated table.

    ``source`` identifies the material set, ``version`` its revision and
    ``fingerprint`` the exact split. Two partitions with the same source are
    internal checks, not independent validation, even when their cell counts
    differ.
    """

    source: str
    version: str
    fingerprint: str

    def __post_init__(self):
        name(self.source)
        name(self.version)
        name(self.fingerprint)

    @property
    def identity(self):
        return (self.source, self.version, self.fingerprint)


def partition_independence(fit, validation):
    """Classify validation evidence as independent, internal or unknown.

    Returns (status, source). ``fit`` and ``validation`` are PartitionIdentity
    values or None. Missing identity is reported as unknown rather than being
    silently treated as independent.
    """
    if fit is None or validation is None:
        return "unknown", "unlabelled"
    if fit.source == validation.source:
        return "internal", fit.source
    return "independent", f"{fit.source}|{validation.source}"
