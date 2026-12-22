"""Serializable contracts shared by the Agent runtime layers."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from collections.abc import Mapping
import re

from ...core import Axis
from ..contracts import Exportable, Rule, fingerprint, frozen, name, names, scalar
from .tool_schema import validate_schema_definition


_PHASES = ("understand", "plan", "authorize", "act", "observe", "verify",
           "accepted", "revise", "ask_user", "pause", "fail")
_RESULTS = ("completed", "blocked", "failed", "paused")
_EVIDENCE_STATES = ("known", "unknown", "conflict", "outside")
_EVIDENCE_LIFECYCLES = ("valid", "pending", "contradicted", "superseded")
_CLAIM_STATES = ("candidate", "verified", "stale", "rejected")
_EVIDENCE_POLICIES = ("source_required", "source_optional", "derived_only")
_MODULE_STATES = ("discovered", "staged", "plugged", "loading", "active",
                  "pending", "dormant", "quarantined", "failed", "unloading",
                  "unplugged", "retired")


def _value(value):
    """Validate and normalize values that cross the runtime boundary."""
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float:
        if not isfinite(value):
            raise ValueError("runtime values must be finite")
        return value
    if isinstance(value, Mapping):
        result = {}
        for key, item in value.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError("runtime mapping keys must be non-empty strings")
            result[key] = _value(item)
        return frozen(result)
    if isinstance(value, (tuple, list)):
        return tuple(_value(item) for item in value)
    raise TypeError("runtime values must be JSON-like data")


def _canonical(value):
    if isinstance(value, Mapping):
        return {key: _canonical(item) for key, item in sorted(value.items())}
    if isinstance(value, tuple):
        return [_canonical(item) for item in value]
    return value


@dataclass(frozen=True)
class AgentTask(Exportable):
    """A user-level task owned by one agent runtime."""

    task_id: str
    goal: str
    workspace: str = "."
    revision: str = "1"
    permissions: tuple[str, ...] = ()
    budget: int | None = None
    context: Mapping = field(default_factory=dict)

    def __post_init__(self):
        name(self.task_id)
        name(self.goal)
        name(self.workspace)
        name(self.revision)
        permissions = names(self.permissions)
        if self.budget is not None and (type(self.budget) is not int or self.budget < 0):
            raise ValueError("agent budget must be a non-negative integer or None")
        object.__setattr__(self, "permissions", permissions)
        object.__setattr__(self, "context", _value(self.context))


@dataclass(frozen=True)
class ToolSpec(Exportable):
    """A registered tool and its externally visible execution contract."""

    tool_id: str
    version: str
    input_schema: Mapping = field(default_factory=dict)
    output_schema: Mapping = field(default_factory=dict)
    permissions: tuple[str, ...] = ()
    side_effects: bool = False
    cost: int = 1
    timeout: int = 30
    reversible: bool = True

    def __post_init__(self):
        name(self.tool_id)
        name(self.version)
        if type(self.side_effects) is not bool or type(self.reversible) is not bool:
            raise TypeError("tool side_effects and reversible must be booleans")
        if type(self.cost) is not int or self.cost < 1:
            raise ValueError("tool cost must be a positive integer")
        if type(self.timeout) is not int or self.timeout < 1:
            raise ValueError("tool timeout must be a positive integer")
        if not isinstance(self.input_schema, Mapping) or not isinstance(self.output_schema, Mapping):
            raise TypeError("tool schemas must be mappings")
        for schema in (self.input_schema, self.output_schema):
            for key in schema:
                name(key)
        object.__setattr__(self, "permissions", names(self.permissions))
        input_schema = _value(self.input_schema)
        output_schema = _value(self.output_schema)
        validate_schema_definition(input_schema, path="input_schema")
        validate_schema_definition(output_schema, path="output_schema")
        object.__setattr__(self, "input_schema", input_schema)
        object.__setattr__(self, "output_schema", output_schema)


@dataclass(frozen=True)
class AxisSpec(Exportable):
    """Metadata that makes one observation axis selectable and replayable."""

    axis: Axis
    version: str = "1"
    domains: tuple[str, ...] = ()
    angles: tuple[str, ...] = ()
    applicability: tuple[str, ...] = ()
    evidence_policy: str = "source_required"

    def __post_init__(self):
        if not isinstance(self.axis, Axis):
            raise TypeError("axis spec axis must be an Axis")
        name(self.axis.key)
        name(self.axis.question)
        if type(self.axis.cost) is not int or self.axis.cost < 1:
            raise ValueError("axis spec cost must be a positive integer")
        if not isinstance(self.axis.fields, tuple) or any(
                not isinstance(field, str) or not field.strip() for field in self.axis.fields):
            raise ValueError("axis spec fields must be a tuple of non-empty text")
        name(self.version)
        if self.evidence_policy not in _EVIDENCE_POLICIES:
            raise ValueError("unknown axis evidence policy")
        object.__setattr__(self, "domains", names(self.domains))
        object.__setattr__(self, "angles", names(self.angles))
        object.__setattr__(self, "applicability", names(self.applicability))

    @property
    def key(self):
        return self.axis.key

    @property
    def fingerprint(self):
        return fingerprint(self)

    @classmethod
    def from_dict(cls, payload):
        if not isinstance(payload, Mapping) or set(payload) != {
                "axis", "version", "domains", "angles", "applicability", "evidence_policy"}:
            raise ValueError("axis spec payload has an unexpected shape")
        axis_payload = payload["axis"]
        if not isinstance(axis_payload, Mapping):
            raise TypeError("axis spec axis must be a mapping")
        axis = Axis(
            axis_payload["key"], axis_payload["question"], axis_payload.get("cost", 1),
            tuple(axis_payload.get("fields", ())),
        )
        return cls(axis, payload["version"], tuple(payload["domains"]),
                   tuple(payload["angles"]), tuple(payload["applicability"]),
                   payload["evidence_policy"])


@dataclass(frozen=True)
class RuleSpec(Exportable):
    """Safe metadata for an executable rule contributed by a module."""

    key: str
    version: str = "1"
    source: str = "local"
    domains: tuple[str, ...] = ()
    applicability: tuple[str, ...] = ()
    evidence_policy: str = "source_required"
    inputs: tuple[str, ...] = ()
    output: str = ""
    principle: str = ""

    def __post_init__(self):
        name(self.key)
        name(self.version)
        name(self.source)
        if self.evidence_policy not in _EVIDENCE_POLICIES:
            raise ValueError("unknown rule evidence policy")
        object.__setattr__(self, "domains", names(self.domains))
        object.__setattr__(self, "applicability", names(self.applicability))
        object.__setattr__(self, "inputs", names(self.inputs))
        name(self.output)
        name(self.principle)

    @classmethod
    def from_rule(cls, rule, *, version="1", source="local", domains=(),
                  applicability=(), evidence_policy="source_required"):
        if not isinstance(rule, Rule):
            raise TypeError("rule must be a Rule")
        return cls(rule.key, version, source, domains, applicability,
                   evidence_policy, rule.inputs, rule.output, rule.principle.key)

    def matches(self, rule):
        if not isinstance(rule, Rule):
            raise TypeError("rule must be a Rule")
        return ((self.key, self.inputs, self.output, self.principle) ==
                (rule.key, rule.inputs, rule.output, rule.principle.key))

    @property
    def fingerprint(self):
        return fingerprint(self)


@dataclass(frozen=True)
class DynamicModuleSpec(Exportable):
    """A DSH-compatible capability package that can be loaded on demand.

    ``requires`` names other module ids.  ``provides`` names capabilities such
    as a Lantern axis family or a memory backend.  ``tools`` are the read-only
    tools contributed to a bound registry.  ``rules`` are registered Lantern
    principles and operations.  Executable handlers stay in the manager's
    private table and therefore never enter an export or an event.
    """

    module_id: str
    version: str
    requires: tuple[str, ...] = ()
    provides: tuple[str, ...] = ()
    permissions: tuple[str, ...] = ()
    tools: tuple[ToolSpec, ...] = ()
    axes: tuple[Axis, ...] = ()
    priority: int = 0
    auto_plug: bool = True
    metadata: Mapping = field(default_factory=dict)
    rules: tuple[Rule, ...] = field(default=(), repr=False, metadata={"private": True})
    source: str = "local"
    cost: int = 1
    risk: str = "low"
    axis_specs: tuple[AxisSpec, ...] = field(default=(), repr=False)
    rule_specs: tuple[RuleSpec, ...] = field(default=(), repr=False)

    def __post_init__(self):
        name(self.module_id)
        name(self.version)
        requires, provides, permissions = names(self.requires), names(self.provides), names(self.permissions)
        if self.module_id in requires:
            raise ValueError("a module cannot require itself")
        if type(self.priority) is not int:
            raise TypeError("module priority must be an integer")
        if type(self.auto_plug) is not bool:
            raise TypeError("module auto_plug must be a boolean")
        name(self.source)
        if type(self.cost) is not int or self.cost < 1:
            raise ValueError("module cost must be a positive integer")
        if self.risk not in ("low", "medium", "high", "critical"):
            raise ValueError("module risk must be low, medium, high or critical")
        if any(not isinstance(tool, ToolSpec) for tool in self.tools):
            raise TypeError("module tools must contain ToolSpec values")
        if any(not isinstance(axis, Axis) for axis in self.axes):
            raise TypeError("module axes must contain Axis values")
        if any(not isinstance(spec, AxisSpec) for spec in self.axis_specs):
            raise TypeError("module axis_specs must contain AxisSpec values")
        if any(not isinstance(spec, RuleSpec) for spec in self.rule_specs):
            raise TypeError("module rule_specs must contain RuleSpec values")
        if any(not isinstance(rule, Rule) for rule in self.rules):
            raise TypeError("module rules must contain Rule values")
        tool_ids = tuple(tool.tool_id for tool in self.tools)
        if len(set(tool_ids)) != len(tool_ids):
            raise ValueError("module tool ids cannot repeat")
        axis_keys = tuple(axis.key for axis in self.axes)
        if len(set(axis_keys)) != len(axis_keys):
            raise ValueError("module axis keys cannot repeat")
        axis_spec_keys = tuple(spec.key for spec in self.axis_specs)
        if len(set(axis_spec_keys)) != len(axis_spec_keys):
            raise ValueError("module axis spec keys cannot repeat")
        if not set(axis_spec_keys).issubset(axis_keys):
            raise ValueError("module axis specs must describe contributed axes")
        rule_spec_keys = tuple(spec.key for spec in self.rule_specs)
        if len(set(rule_spec_keys)) != len(rule_spec_keys):
            raise ValueError("module rule spec keys cannot repeat")
        rule_keys = tuple(rule.key for rule in self.rules)
        if len(set(rule_keys)) != len(rule_keys):
            raise ValueError("module rule keys cannot repeat")
        if not set(rule_spec_keys).issubset(rule_keys):
            raise ValueError("module rule specs must describe contributed rules")
        for axis in self.axes:
            name(axis.key)
            name(axis.question)
            if type(axis.cost) is not int or axis.cost < 1:
                raise ValueError("module axis cost must be a positive integer")
        if not isinstance(self.metadata, Mapping):
            raise TypeError("module metadata must be a mapping")
        object.__setattr__(self, "requires", requires)
        object.__setattr__(self, "provides", provides)
        object.__setattr__(self, "permissions", permissions)
        object.__setattr__(self, "tools", tuple(self.tools))
        object.__setattr__(self, "axes", tuple(self.axes))
        object.__setattr__(self, "axis_specs", tuple(self.axis_specs))
        object.__setattr__(self, "rule_specs", tuple(self.rule_specs))
        object.__setattr__(self, "rules", tuple(self.rules))
        object.__setattr__(self, "metadata", _value(self.metadata))


@dataclass(frozen=True)
class ModuleEvent(Exportable):
    """A public lifecycle fact emitted by :class:`DynamicModuleManager`."""

    sequence: int
    module_id: str
    version: str
    kind: str
    state: str
    previous_state: str | None = None
    reason: str | None = None
    generation: int = 0

    def __post_init__(self):
        if type(self.sequence) is not int or self.sequence < 0:
            raise ValueError("module event sequence must be a non-negative integer")
        for value in (self.module_id, self.version, self.kind, self.state):
            name(value)
        if self.state not in _MODULE_STATES:
            raise ValueError("unknown module state")
        if self.previous_state is not None and self.previous_state not in _MODULE_STATES:
            raise ValueError("unknown previous module state")
        if self.reason is not None and (not isinstance(self.reason, str) or not self.reason.strip()):
            raise ValueError("module event reason must be non-empty text")
        if type(self.generation) is not int or self.generation < 0:
            raise ValueError("module generation must be a non-negative integer")


@dataclass(frozen=True)
class DynamicModuleInfo(Exportable):
    """A safe inspection view of one discovered module."""

    spec: DynamicModuleSpec
    state: str
    requested: bool = False
    reason: str | None = None
    active_tools: tuple[str, ...] = ()
    active_axes: tuple[str, ...] = ()
    active_rules: tuple[str, ...] = ()
    approved: bool = False
    approval_reason: str | None = None
    approval_actor: str | None = None
    approval_credential_digest: str | None = None

    def __post_init__(self):
        if not isinstance(self.spec, DynamicModuleSpec):
            raise TypeError("module info spec must be a DynamicModuleSpec")
        if self.state not in _MODULE_STATES:
            raise ValueError("unknown module state")
        if type(self.requested) is not bool:
            raise TypeError("module requested must be a boolean")
        if type(self.approved) is not bool:
            raise TypeError("module approved must be a boolean")
        if self.reason is not None and (not isinstance(self.reason, str) or not self.reason.strip()):
            raise ValueError("module reason must be non-empty text")
        if self.approval_reason is not None and (
                not isinstance(self.approval_reason, str) or not self.approval_reason.strip()):
            raise ValueError("module approval reason must be non-empty text")
        if self.approval_actor is not None:
            name(self.approval_actor)
        if self.approval_credential_digest is not None:
            if (not isinstance(self.approval_credential_digest, str)
                    or len(self.approval_credential_digest) != 64
                    or any(character not in "0123456789abcdef"
                           for character in self.approval_credential_digest)):
                raise ValueError("module approval credential digest must be a SHA-256 hex string")
        object.__setattr__(self, "active_tools", names(self.active_tools))
        object.__setattr__(self, "active_axes", names(self.active_axes))
        object.__setattr__(self, "active_rules", names(self.active_rules))


@dataclass(frozen=True)
class DynamicModuleSnapshot(Exportable):
    """The capability, axis and rule set frozen at an Agent decision boundary."""

    generation: int
    active: tuple[tuple[str, str], ...] = ()
    capabilities: tuple[str, ...] = ()
    axes: tuple[str, ...] = ()
    rules: tuple[str, ...] = ()
    axis_generation: int = 0
    rule_generation: int = 0

    def __post_init__(self):
        if type(self.generation) is not int or self.generation < 0:
            raise ValueError("module snapshot generation must be a non-negative integer")
        active = tuple(tuple(item) for item in self.active)
        if any(len(item) != 2 or not all(isinstance(value, str) and value.strip() for value in item)
               for item in active):
            raise ValueError("active modules must be (id, version) pairs")
        object.__setattr__(self, "active", active)
        object.__setattr__(self, "capabilities", names(self.capabilities))
        object.__setattr__(self, "axes", names(self.axes))
        object.__setattr__(self, "rules", names(self.rules))
        for value, label in ((self.axis_generation, "axis"), (self.rule_generation, "rule")):
            if type(value) is not int or value < 0:
                raise ValueError(f"{label} snapshot generation must be a non-negative integer")


@dataclass(frozen=True)
class EvidenceRecord(Exportable):
    """A public description of one observation used by a projection.

    The record stores provenance and a scalar observation value.  It does not
    store raw model responses or executable readers.  A projection can be
    replayed from the record's identity and the domain rules without treating
    a previous answer as an independent fact.
    """

    evidence_id: str
    task_id: str
    subject: str
    revision: str
    axis: str
    status: str
    value: object = None
    source: str | None = None
    source_scope: str | None = None
    projection_id: str | None = None
    lifecycle: str = "valid"
    source_id: str | None = field(default=None, metadata={"optional": True})

    def __post_init__(self):
        for value in (self.evidence_id, self.task_id, self.subject, self.revision, self.axis):
            name(value)
        if self.status not in _EVIDENCE_STATES:
            raise ValueError("unknown evidence state")
        if self.lifecycle not in _EVIDENCE_LIFECYCLES:
            raise ValueError("unknown evidence lifecycle")
        if self.status != "unknown" and self.source is None:
            raise ValueError("non-unknown evidence requires a source")
        if self.status == "known":
            scalar(self.value)
        elif self.value is not None:
            raise ValueError("non-known evidence cannot contain a value")
        if self.source is not None:
            name(self.source)
        if self.source_scope is not None:
            name(self.source_scope)
        if self.projection_id is not None:
            name(self.projection_id)
        if self.source_id is not None:
            name(self.source_id)

    @property
    def fingerprint(self):
        return fingerprint(self)


@dataclass(frozen=True)
class DerivedClaim(Exportable):
    """A result view that remains linked to evidence and approved rules."""

    claim_id: str
    task_id: str
    subject: str
    revision: str
    projection_id: str
    key: str
    value: object
    status: str
    evidence_refs: tuple[str, ...] = ()
    rule_refs: tuple[str, ...] = ()
    source_scope: str | None = None
    reason: str | None = None

    def __post_init__(self):
        for value in (self.claim_id, self.task_id, self.subject, self.revision,
                      self.projection_id, self.key):
            name(value)
        if self.status not in _CLAIM_STATES:
            raise ValueError("unknown claim state")
        scalar(self.value)
        object.__setattr__(self, "evidence_refs", names(self.evidence_refs))
        object.__setattr__(self, "rule_refs", names(self.rule_refs))
        if self.source_scope is not None:
            name(self.source_scope)
        if self.reason is not None:
            name(self.reason)

    @property
    def fingerprint(self):
        return fingerprint(self)


@dataclass(frozen=True)
class ActionProposal(Exportable):
    """A proposed tool call before authorization and execution."""

    action_id: str
    task_id: str
    tool_id: str
    arguments: Mapping = field(default_factory=dict)
    expected_effect: str = ""
    required_permissions: tuple[str, ...] = ()
    evidence_refs: tuple[str, ...] = ()
    estimated_cost: int = 1
    rollback_plan: str | None = None
    tool_version: str | None = None
    tool_generation: int | None = None

    def __post_init__(self):
        for value in (self.action_id, self.task_id, self.tool_id):
            name(value)
        if not isinstance(self.expected_effect, str):
            raise TypeError("expected_effect must be text")
        if self.rollback_plan is not None and not isinstance(self.rollback_plan, str):
            raise TypeError("rollback_plan must be text or None")
        if self.tool_version is not None:
            name(self.tool_version)
        if self.tool_generation is not None and (
                type(self.tool_generation) is not int or self.tool_generation < 1):
            raise ValueError("tool_generation must be a positive integer or None")
        if type(self.estimated_cost) is not int or self.estimated_cost < 1:
            raise ValueError("estimated_cost must be a positive integer")
        object.__setattr__(self, "arguments", _value(self.arguments))
        object.__setattr__(self, "required_permissions", names(self.required_permissions))
        object.__setattr__(self, "evidence_refs", names(self.evidence_refs))


@dataclass(frozen=True)
class ActionResult(Exportable):
    """A tool result that can be placed in the evidence and event log."""

    action_id: str
    status: str
    output: object = None
    evidence_refs: tuple[str, ...] = ()
    changed_resources: tuple[str, ...] = ()
    actual_cost: int = 0
    reversible: bool = True
    error: str | None = None
    replayed: bool = False
    tool_id: str | None = None
    tool_version: str | None = None
    tool_generation: int | None = None

    def __post_init__(self):
        name(self.action_id)
        if self.status not in _RESULTS:
            raise ValueError("unknown action result status")
        if type(self.actual_cost) is not int or self.actual_cost < 0:
            raise ValueError("actual_cost must be a non-negative integer")
        if type(self.reversible) is not bool or type(self.replayed) is not bool:
            raise TypeError("reversible and replayed must be booleans")
        if self.tool_id is not None:
            name(self.tool_id)
        if self.tool_version is not None:
            name(self.tool_version)
        if self.tool_generation is not None and (
                type(self.tool_generation) is not int or self.tool_generation < 1):
            raise ValueError("tool_generation must be a positive integer or None")
        if self.error is not None and (not isinstance(self.error, str) or not self.error.strip()):
            raise ValueError("error must be non-empty text when supplied")
        object.__setattr__(self, "output", _value(self.output))
        object.__setattr__(self, "evidence_refs", names(self.evidence_refs))
        object.__setattr__(self, "changed_resources", names(self.changed_resources))


@dataclass(frozen=True)
class AgentEvent(Exportable):
    """One public state transition in a task run."""

    sequence: int
    task_id: str
    kind: str
    phase: str
    payload: Mapping = field(default_factory=dict)
    action_id: str | None = None

    def __post_init__(self):
        if type(self.sequence) is not int or self.sequence < 0:
            raise ValueError("event sequence must be a non-negative integer")
        name(self.task_id)
        name(self.kind)
        if self.phase not in _PHASES:
            raise ValueError("unknown agent phase")
        if self.action_id is not None:
            name(self.action_id)
        object.__setattr__(self, "payload", _value(self.payload))


@dataclass(frozen=True)
class ProjectionRecord(Exportable):
    """Public metadata for one Lantern projection.

    Evidence records and derived claims live on :class:`AgentState`.  This
    record carries their references without embedding raw source text.
    """

    projection_id: str
    task_id: str
    subject: str
    revision: str
    domain_version: str
    status: str
    answers: Mapping = field(default_factory=dict)
    missing: tuple[str, ...] = ()
    needs: tuple[str, ...] = ()
    spent: int = 0
    stale: bool = False
    result_digest: str = ""
    cycles: tuple[Mapping, ...] = ()
    evidence_refs: tuple[str, ...] = field(default=(), metadata={"optional": True})
    claim_refs: tuple[str, ...] = field(default=(), metadata={"optional": True})
    module_generation: int | None = None
    axis_generation: int | None = None
    rule_generation: int | None = None
    initial_module_generation: int | None = None
    initial_axis_generation: int | None = None
    initial_rule_generation: int | None = None

    def __post_init__(self):
        for value in (self.projection_id, self.task_id, self.subject, self.revision,
                      self.domain_version, self.status):
            name(value)
        object.__setattr__(self, "answers", _value(self.answers))
        object.__setattr__(self, "missing", names(self.missing))
        object.__setattr__(self, "needs", names(self.needs))
        if type(self.spent) is not int or self.spent < 0:
            raise ValueError("projection spent must be a non-negative integer")
        if type(self.stale) is not bool:
            raise TypeError("projection stale must be a boolean")
        if re.fullmatch(r"[0-9a-f]{64}", self.result_digest) is None:
            raise ValueError("projection result digest must be a SHA-256 hex string")
        if not isinstance(self.cycles, (tuple, list)):
            raise TypeError("projection cycles must be a sequence")
        object.__setattr__(self, "cycles", tuple(_value(cycle) for cycle in self.cycles))
        object.__setattr__(self, "evidence_refs", names(self.evidence_refs))
        object.__setattr__(self, "claim_refs", names(self.claim_refs))
        for value, label in (
                (self.module_generation, "module"), (self.axis_generation, "axis"),
                (self.rule_generation, "rule"),
                (self.initial_module_generation, "initial module"),
                (self.initial_axis_generation, "initial axis"),
                (self.initial_rule_generation, "initial rule")):
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError(f"{label} generation must be a non-negative integer or None")


@dataclass(frozen=True)
class AgentState(Exportable):
    """Serializable task state.  Private executors never enter this object."""

    task: AgentTask
    phase: str = "understand"
    spent: int = 0
    pending: tuple[ActionProposal, ...] = ()
    results: tuple[ActionResult, ...] = ()
    events: tuple[AgentEvent, ...] = ()
    evidence: tuple[EvidenceRecord, ...] = field(default=(), metadata={"optional": True})
    claims: tuple[DerivedClaim, ...] = field(default=(), metadata={"optional": True})

    def __post_init__(self):
        if not isinstance(self.task, AgentTask):
            raise TypeError("state task must be an AgentTask")
        if self.phase not in _PHASES:
            raise ValueError("unknown agent phase")
        if type(self.spent) is not int or self.spent < 0:
            raise ValueError("spent must be a non-negative integer")
        if any(not isinstance(x, ActionProposal) for x in self.pending):
            raise TypeError("pending must contain ActionProposal values")
        if any(not isinstance(x, ActionResult) for x in self.results):
            raise TypeError("results must contain ActionResult values")
        if any(not isinstance(x, AgentEvent) for x in self.events):
            raise TypeError("events must contain AgentEvent values")
        if any(not isinstance(x, EvidenceRecord) for x in self.evidence):
            raise TypeError("evidence must contain EvidenceRecord values")
        if any(not isinstance(x, DerivedClaim) for x in self.claims):
            raise TypeError("claims must contain DerivedClaim values")
        evidence_ids = tuple(record.evidence_id for record in self.evidence)
        claim_ids = tuple(claim.claim_id for claim in self.claims)
        if len(set(evidence_ids)) != len(evidence_ids):
            raise ValueError("evidence ids must be unique")
        if len(set(claim_ids)) != len(claim_ids):
            raise ValueError("claim ids must be unique")
        if any(record.task_id != self.task.task_id for record in self.evidence):
            raise ValueError("evidence belongs to another task")
        if any(claim.task_id != self.task.task_id for claim in self.claims):
            raise ValueError("claim belongs to another task")
        if any(not set(claim.evidence_refs).issubset(evidence_ids) for claim in self.claims):
            raise ValueError("claim references unknown evidence")
        for event in self.events:
            if event.kind != "projection_completed" or "projection_id" not in event.payload:
                continue
            event_evidence = names(event.payload.get("evidence_refs", ()))
            event_claims = names(event.payload.get("claim_refs", ()))
            if not set(event_evidence).issubset(evidence_ids):
                raise ValueError("projection event references unknown evidence")
            if not set(event_claims).issubset(claim_ids):
                raise ValueError("projection event references unknown claims")

    @classmethod
    def from_dict(cls, payload, *, task=None):
        """Restore a public state export without restoring private handlers."""
        if not isinstance(payload, Mapping):
            raise TypeError("agent state payload must be a mapping")
        required = {"task", "phase", "spent", "pending", "results", "events"}
        optional = {"evidence", "claims"}
        if not required.issubset(payload) or not set(payload).issubset(required | optional):
            raise ValueError("agent state payload has an unexpected shape")
        saved_task = AgentTask(**payload["task"])
        if task is not None:
            if not isinstance(task, AgentTask):
                raise TypeError("task must be an AgentTask or None")
            if saved_task != task:
                raise ValueError("restored state belongs to another task")
        else:
            task = saved_task

        def records(key):
            values = payload[key]
            if not isinstance(values, (tuple, list)):
                raise TypeError(f"agent state {key} must be a sequence")
            return tuple(values)

        pending = tuple(ActionProposal(**item) for item in records("pending"))
        results = tuple(ActionResult(**item) for item in records("results"))
        events = tuple(AgentEvent(**item) for item in records("events"))
        evidence = tuple(EvidenceRecord(**item) for item in records("evidence")) \
            if "evidence" in payload else ()
        claims = tuple(DerivedClaim(**item) for item in records("claims")) \
            if "claims" in payload else ()
        if any(proposal.task_id != task.task_id for proposal in pending):
            raise ValueError("pending action belongs to another task")
        if any(event.task_id != task.task_id for event in events):
            raise ValueError("event belongs to another task")
        if tuple(event.sequence for event in events) != tuple(range(len(events))):
            raise ValueError("agent event sequence is not contiguous")
        projection_fields = set(ProjectionRecord.__dataclass_fields__)
        evidence_ids = {record.evidence_id for record in evidence}
        claim_ids = {claim.claim_id for claim in claims}
        for event in events:
            if event.kind != "projection_completed" or "projection_id" not in event.payload:
                continue
            missing_projection_fields = projection_fields.difference(event.payload)
            if missing_projection_fields.difference({"evidence_refs", "claim_refs"}):
                raise ValueError("projection event record is incomplete")
            try:
                ProjectionRecord(**{
                    key: event.payload.get(key, ())
                    for key in projection_fields
                })
            except (TypeError, ValueError) as error:
                raise ValueError("projection event record is invalid") from error
            if event.payload.get("projection_spent") != event.payload["spent"]:
                raise ValueError("projection event spent values do not match")
            event_evidence = names(event.payload.get("evidence_refs", ()))
            event_claims = names(event.payload.get("claim_refs", ()))
            if not set(event_evidence).issubset(evidence_ids):
                raise ValueError("projection event references unknown evidence")
            if not set(event_claims).issubset(claim_ids):
                raise ValueError("projection event references unknown claims")
        if type(payload["spent"]) is not int or payload["spent"] < 0:
            raise ValueError("restored state spent must be a non-negative integer")
        if task.budget is not None and payload["spent"] > task.budget:
            raise ValueError("restored state exceeds the task budget")
        from .projection_proof import validate_import
        validate_import(task, events, evidence, claims)
        return cls(task, payload["phase"], payload["spent"], pending, results, events,
                   evidence, claims)


