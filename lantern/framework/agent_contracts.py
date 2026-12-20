"""Serializable contracts shared by the Agent runtime layers."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from collections.abc import Mapping
import re

from ..core import Axis
from .contracts import Exportable, Rule, frozen, name, names
from .tool_schema import validate_schema_definition


_PHASES = ("understand", "plan", "authorize", "act", "observe", "verify",
           "accepted", "revise", "ask_user", "pause", "fail")
_RESULTS = ("completed", "blocked", "failed", "paused")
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
        if any(not isinstance(rule, Rule) for rule in self.rules):
            raise TypeError("module rules must contain Rule values")
        tool_ids = tuple(tool.tool_id for tool in self.tools)
        if len(set(tool_ids)) != len(tool_ids):
            raise ValueError("module tool ids cannot repeat")
        axis_keys = tuple(axis.key for axis in self.axes)
        if len(set(axis_keys)) != len(axis_keys):
            raise ValueError("module axis keys cannot repeat")
        rule_keys = tuple(rule.key for rule in self.rules)
        if len(set(rule_keys)) != len(rule_keys):
            raise ValueError("module rule keys cannot repeat")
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
    """Public, evidence-free metadata for one Lantern projection."""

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

    @classmethod
    def from_dict(cls, payload, *, task=None):
        """Restore a public state export without restoring private handlers."""
        if not isinstance(payload, Mapping):
            raise TypeError("agent state payload must be a mapping")
        required = {"task", "phase", "spent", "pending", "results", "events"}
        if set(payload) != required:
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
        if any(proposal.task_id != task.task_id for proposal in pending):
            raise ValueError("pending action belongs to another task")
        if any(event.task_id != task.task_id for event in events):
            raise ValueError("event belongs to another task")
        if tuple(event.sequence for event in events) != tuple(range(len(events))):
            raise ValueError("agent event sequence is not contiguous")
        projection_fields = set(ProjectionRecord.__dataclass_fields__)
        for event in events:
            if event.kind != "projection_completed" or "projection_id" not in event.payload:
                continue
            if not projection_fields.issubset(event.payload):
                raise ValueError("projection event record is incomplete")
            try:
                ProjectionRecord(**{key: event.payload[key] for key in projection_fields})
            except (TypeError, ValueError) as error:
                raise ValueError("projection event record is invalid") from error
            if event.payload.get("projection_spent") != event.payload["spent"]:
                raise ValueError("projection event spent values do not match")
        if type(payload["spent"]) is not int or payload["spent"] < 0:
            raise ValueError("restored state spent must be a non-negative integer")
        if task.budget is not None and payload["spent"] > task.budget:
            raise ValueError("restored state exceeds the task budget")
        return cls(task, payload["phase"], payload["spent"], pending, results, events)


