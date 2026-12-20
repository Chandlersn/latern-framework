"""A small, replayable runtime contract for a general-purpose agent.

The runtime deliberately starts with read-only tools.  A model may propose an
action, but the registry, permission set and budget decide whether that action
can run.  All state transitions remain ordinary data so a run can be replayed
without a model or a live tool.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from hashlib import sha256
import json
from math import isfinite
from collections.abc import Callable, Mapping

from ..core import Axis
from .contracts import Exportable, frozen, name, names


_PHASES = ("understand", "plan", "authorize", "act", "observe", "verify",
           "accepted", "revise", "ask_user", "pause", "fail")
_RESULTS = ("completed", "blocked", "failed", "paused")
_MODULE_STATES = ("discovered", "staged", "plugged", "loading", "active",
                  "pending", "dormant", "quarantined", "failed", "unloading",
                  "unplugged", "retired")


def _private():
    return field(repr=False, compare=False, metadata={"private": True})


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
        object.__setattr__(self, "input_schema", _value(self.input_schema))
        object.__setattr__(self, "output_schema", _value(self.output_schema))


@dataclass(frozen=True)
class DynamicModuleSpec(Exportable):
    """A DSH-compatible capability package that can be loaded on demand.

    ``requires`` names other module ids.  ``provides`` names capabilities such
    as a Lantern axis family or a memory backend.  ``tools`` are the read-only
    tools contributed to a bound registry.  Executable handlers stay in the
    manager's private table and therefore never enter an export or an event.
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
        if any(not isinstance(tool, ToolSpec) for tool in self.tools):
            raise TypeError("module tools must contain ToolSpec values")
        if any(not isinstance(axis, Axis) for axis in self.axes):
            raise TypeError("module axes must contain Axis values")
        tool_ids = tuple(tool.tool_id for tool in self.tools)
        if len(set(tool_ids)) != len(tool_ids):
            raise ValueError("module tool ids cannot repeat")
        axis_keys = tuple(axis.key for axis in self.axes)
        if len(set(axis_keys)) != len(axis_keys):
            raise ValueError("module axis keys cannot repeat")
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

    def __post_init__(self):
        if not isinstance(self.spec, DynamicModuleSpec):
            raise TypeError("module info spec must be a DynamicModuleSpec")
        if self.state not in _MODULE_STATES:
            raise ValueError("unknown module state")
        if type(self.requested) is not bool:
            raise TypeError("module requested must be a boolean")
        if self.reason is not None and (not isinstance(self.reason, str) or not self.reason.strip()):
            raise ValueError("module reason must be non-empty text")
        object.__setattr__(self, "active_tools", names(self.active_tools))
        object.__setattr__(self, "active_axes", names(self.active_axes))


@dataclass(frozen=True)
class DynamicModuleSnapshot(Exportable):
    """The capability set frozen at an Agent decision boundary."""

    generation: int
    active: tuple[tuple[str, str], ...] = ()
    capabilities: tuple[str, ...] = ()
    axes: tuple[str, ...] = ()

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


class ReadOnlyToolRegistry:
    """Register read-only handlers and replay identical calls deterministically."""

    def __init__(self):
        self._specs = {}
        self._handlers = {}
        self._cache = {}
        self._generations = {}
        self._owners = {}

    def register(self, spec, handler, *, owner=None):
        if not isinstance(spec, ToolSpec):
            raise TypeError("spec must be a ToolSpec")
        if spec.side_effects:
            raise ValueError("ReadOnlyToolRegistry cannot register side-effecting tools")
        if not callable(handler):
            raise TypeError("handler must be callable")
        if owner is not None:
            name(owner)
        if spec.tool_id in self._specs:
            raise ValueError("tool_id is already registered")
        self._specs[spec.tool_id] = spec
        self._handlers[spec.tool_id] = handler
        self._owners[spec.tool_id] = owner
        self._generations[spec.tool_id] = self._generations.get(spec.tool_id, 0) + 1
        return spec

    def unregister(self, tool_id, *, owner=None):
        """Remove one contribution and advance its binding generation.

        A module can only remove the contribution it owns.  Returning ``False``
        for an owner mismatch makes a stale disposer harmless and observable to
        the caller without allowing it to remove a replacement contribution.
        """
        if not isinstance(tool_id, str) or not tool_id.strip():
            raise ValueError("tool_id must be non-empty text")
        if tool_id not in self._specs:
            return False
        current_owner = self._owners.get(tool_id)
        if owner is not None and current_owner != owner:
            return False
        self._specs.pop(tool_id, None)
        self._handlers.pop(tool_id, None)
        self._owners.pop(tool_id, None)
        self._generations[tool_id] = self._generations.get(tool_id, 0) + 1
        # Cached output is tied to a tool version and must not survive a new
        # owner binding under the same public id.
        self._cache.clear()
        return True

    def spec(self, tool_id):
        if not isinstance(tool_id, str) or tool_id not in self._specs:
            raise KeyError("unknown tool")
        return self._specs[tool_id]

    def describe(self):
        return tuple(self._specs.values())

    def binding_generation(self, tool_id):
        if not isinstance(tool_id, str) or not tool_id.strip():
            raise ValueError("tool_id must be non-empty text")
        return self._generations.get(tool_id, 0)

    def owner(self, tool_id):
        if not isinstance(tool_id, str) or not tool_id.strip():
            raise ValueError("tool_id must be non-empty text")
        return self._owners.get(tool_id)

    def _signature(self, proposal, spec):
        raw = json.dumps({"tool": spec.tool_id, "version": spec.version,
                          "arguments": _canonical(proposal.arguments)},
                         ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return sha256(raw.encode("utf-8")).hexdigest()

    def execute(self, proposal, *, permissions=(), remaining=None, expected_generation=None):
        if not isinstance(proposal, ActionProposal):
            raise TypeError("proposal must be an ActionProposal")
        if expected_generation is not None and (
                type(expected_generation) is not int or expected_generation < 1):
            raise ValueError("expected_generation must be a positive integer or None")
        current_generation = self.binding_generation(proposal.tool_id)
        if expected_generation is not None and current_generation != expected_generation:
            current_spec = self._specs.get(proposal.tool_id)
            return ActionResult(
                proposal.action_id,
                "blocked",
                error="capability_snapshot_stale" if current_spec is not None else "capability_unavailable",
                tool_id=current_spec.tool_id if current_spec else proposal.tool_id,
                tool_version=current_spec.version if current_spec else None,
                tool_generation=current_generation or None,
            )
        spec = self.spec(proposal.tool_id)
        current_generation = self.binding_generation(spec.tool_id)
        if proposal.tool_version is not None and proposal.tool_version != spec.version:
            return ActionResult(proposal.action_id, "blocked", error="tool_version_mismatch",
                                tool_id=spec.tool_id, tool_version=spec.version,
                                tool_generation=current_generation)
        granted = set(names(permissions))
        missing = tuple(p for p in spec.permissions if p not in granted)
        if missing or not set(spec.permissions).issubset(proposal.required_permissions):
            return ActionResult(proposal.action_id, "blocked", error="permission_denied",
                                tool_id=spec.tool_id, tool_version=spec.version,
                                tool_generation=current_generation)
        if remaining is not None and (type(remaining) is not int or remaining < 0):
            raise ValueError("remaining must be a non-negative integer or None")
        if remaining is not None and spec.cost > remaining:
            return ActionResult(proposal.action_id, "blocked", error="budget_exhausted",
                                tool_id=spec.tool_id, tool_version=spec.version,
                                tool_generation=current_generation)
        signature = self._signature(proposal, spec)
        if signature in self._cache:
            return replace(self._cache[signature], action_id=proposal.action_id, replayed=True)
        try:
            output = self._handlers[spec.tool_id](dict(proposal.arguments))
            result = ActionResult(proposal.action_id, "completed", output,
                                  actual_cost=spec.cost, reversible=spec.reversible,
                                  tool_id=spec.tool_id, tool_version=spec.version,
                                  tool_generation=current_generation)
        except Exception:
            result = ActionResult(proposal.action_id, "failed", error="tool_execution_failed",
                                  actual_cost=spec.cost, reversible=spec.reversible,
                                  tool_id=spec.tool_id, tool_version=spec.version,
                                  tool_generation=current_generation)
        self._cache[signature] = result
        return result


@dataclass
class _ModuleEntry:
    spec: DynamicModuleSpec
    handlers: dict[str, Callable]
    cleanup: Callable | None = None
    state: str = "discovered"
    requested: bool = False
    reason: str | None = None
    active_tools: tuple[str, ...] = ()
    active_axes: tuple[str, ...] = ()
    granted_permissions: tuple[str, ...] = ()


class DynamicAxisCatalog:
    """Owner-aware axis registrations contributed by dynamic modules."""

    def __init__(self):
        self._axes: dict[str, Axis] = {}
        self._owners: dict[str, str | None] = {}
        self._generations: dict[str, int] = {}
        self._generation = 0

    @property
    def generation(self):
        return self._generation

    def register(self, axis, *, owner=None):
        if not isinstance(axis, Axis):
            raise TypeError("axis must be an Axis")
        name(axis.key)
        name(axis.question)
        if type(axis.cost) is not int or axis.cost < 1:
            raise ValueError("axis cost must be a positive integer")
        if not isinstance(axis.fields, tuple) or any(not isinstance(field, str) or not field.strip()
                                                     for field in axis.fields):
            raise ValueError("axis fields must be a tuple of non-empty text")
        if owner is not None:
            name(owner)
        if axis.key in self._axes:
            raise ValueError("axis key is already registered")
        self._axes[axis.key] = axis
        self._owners[axis.key] = owner
        self._generations[axis.key] = self._generations.get(axis.key, 0) + 1
        self._generation += 1
        return axis

    def unregister(self, axis_key, *, owner=None):
        name(axis_key)
        if axis_key not in self._axes:
            return False
        if owner is not None and self._owners.get(axis_key) != owner:
            return False
        self._axes.pop(axis_key, None)
        self._owners.pop(axis_key, None)
        self._generations[axis_key] = self._generations.get(axis_key, 0) + 1
        self._generation += 1
        return True

    def axis(self, axis_key):
        name(axis_key)
        try:
            return self._axes[axis_key]
        except KeyError as error:
            raise KeyError("unknown axis") from error

    def describe(self):
        return tuple(self._axes[key] for key in sorted(self._axes))

    def compile_lantern(self, *, version, rules=()):
        """Compile active axis contributions into an immutable Lantern domain.

        The returned domain captures the current catalog.  Later plug or
        unplug operations do not mutate it.  Its version carries both the
        caller's domain label and the catalog generation for memory and replay
        guards.
        """
        from .engine import Lantern

        name(version)
        snapshot_version = f"{version}@axes-{self._generation}"
        return Lantern(self.describe(), rules, version=snapshot_version)

    def binding_generation(self, axis_key):
        name(axis_key)
        return self._generations.get(axis_key, 0)

    def owner(self, axis_key):
        name(axis_key)
        return self._owners.get(axis_key)


class DynamicModuleManager:
    """Manage DSH-style dynamic capabilities for an Agent runtime.

    This is a protocol-level integration with DSH's Cordis lifecycle.  A
    module owns every registration it makes, dependencies can leave a module
    pending, and unloading first removes dependents before running the module's
    cleanup callback.  The manager is intentionally limited to read-only tool
    contributions in this first implementation.  Axis, memory and validator
    packages can still advertise themselves through ``provides`` and attach
    their own non-executable consumers later.
    """

    def __init__(self, registry=None, axis_catalog=None):
        if registry is not None and not isinstance(registry, ReadOnlyToolRegistry):
            raise TypeError("module registry must be a ReadOnlyToolRegistry or None")
        if axis_catalog is not None and not isinstance(axis_catalog, DynamicAxisCatalog):
            raise TypeError("axis_catalog must be a DynamicAxisCatalog or None")
        self.registry = registry
        self.axis_catalog = axis_catalog
        self._entries: dict[str, _ModuleEntry] = {}
        self._events: list[ModuleEvent] = []
        self._generation = 0

    @property
    def events(self):
        return tuple(self._events)

    @property
    def generation(self):
        return self._generation

    def bind_registry(self, registry):
        if not isinstance(registry, ReadOnlyToolRegistry):
            raise TypeError("module registry must be a ReadOnlyToolRegistry")
        if self.registry is not None and self.registry is not registry:
            raise ValueError("module manager is already bound to another registry")
        self.registry = registry
        return registry

    def bind_axis_catalog(self, axis_catalog):
        if not isinstance(axis_catalog, DynamicAxisCatalog):
            raise TypeError("axis_catalog must be a DynamicAxisCatalog")
        if self.axis_catalog is not None and self.axis_catalog is not axis_catalog:
            raise ValueError("module manager is already bound to another axis catalog")
        self.axis_catalog = axis_catalog
        return axis_catalog

    def _emit(self, entry, kind, *, state=None, reason=None):
        previous = entry.state
        if state is not None:
            if state not in _MODULE_STATES:
                raise ValueError("unknown module state")
            entry.state = state
        if (previous == "active") != (entry.state == "active"):
            self._generation += 1
        event = ModuleEvent(len(self._events), entry.spec.module_id, entry.spec.version,
                            kind, entry.state, previous, reason, self._generation)
        self._events.append(event)
        return event

    def _info(self, entry):
        return DynamicModuleInfo(entry.spec, entry.state, entry.requested,
                                 entry.reason, entry.active_tools, entry.active_axes)

    def info(self, module_id):
        entry = self._entries.get(module_id)
        if entry is None:
            raise KeyError("unknown module")
        return self._info(entry)

    def describe(self):
        return tuple(self._info(self._entries[key]) for key in sorted(self._entries))

    def snapshot(self):
        active = tuple(sorted((entry.spec.module_id, entry.spec.version)
                              for entry in self._entries.values() if entry.state == "active"))
        capabilities = tuple(sorted({capability for entry in self._entries.values()
                                     if entry.state == "active"
                                     for capability in entry.spec.provides}))
        axes = tuple(sorted({axis.key for entry in self._entries.values()
                             if entry.state == "active" for axis in entry.spec.axes}))
        return DynamicModuleSnapshot(self._generation, active, capabilities, axes)

    def compile_lantern(self, *, version, rules=()):
        """Compile the currently active module-owned axes into a domain."""
        if self.axis_catalog is None:
            raise RuntimeError("an axis catalog is required to compile a Lantern domain")
        name(version)
        from .engine import Lantern

        snapshot_version = f"{version}@modules-{self._generation}.axes-{self.axis_catalog.generation}"
        return Lantern(self.axis_catalog.describe(), rules, version=snapshot_version)

    def _validate_registration(self, spec, handlers):
        if not isinstance(spec, DynamicModuleSpec):
            raise TypeError("spec must be a DynamicModuleSpec")
        handlers = {} if handlers is None else dict(handlers)
        expected = {tool.tool_id for tool in spec.tools}
        if set(handlers) != expected:
            raise ValueError("module handlers must exactly match module tools")
        if any(not isinstance(tool_id, str) or not tool_id.strip() for tool_id in handlers):
            raise ValueError("module handler keys must be non-empty text")
        if any(not callable(handler) for handler in handlers.values()):
            raise TypeError("module handlers must be callable")
        return handlers

    def discover(self, spec, handlers=None, cleanup=None, *, replace=False):
        """Add or refresh a candidate without activating it."""
        handlers = self._validate_registration(spec, handlers)
        if cleanup is not None and not callable(cleanup):
            raise TypeError("module cleanup must be callable or None")
        current = self._entries.get(spec.module_id)
        if current is not None and current.state == "active":
            if not replace:
                raise ValueError("cannot replace an active module without reload")
            raise ValueError("use reload() for an active module")
        if current is not None and current.requested and not replace:
            raise ValueError("cannot replace a requested module without reload")
        entry = _ModuleEntry(spec, handlers, cleanup)
        self._entries[spec.module_id] = entry
        self._emit(entry, "module_discovered", state="discovered")
        return self._info(entry)

    def _missing_permissions(self, entry, permissions):
        granted = set(names(permissions))
        return tuple(permission for permission in entry.spec.permissions if permission not in granted)

    def stage(self, module_id, *, permissions=()):
        entry = self._entries.get(module_id)
        if entry is None:
            raise KeyError("unknown module")
        if entry.state == "retired":
            raise RuntimeError("module is retired")
        if entry.state == "active":
            return self._info(entry)
        missing = self._missing_permissions(entry, permissions)
        if missing:
            entry.reason = "permission_denied:" + ",".join(missing)
            self._emit(entry, "module_quarantined", state="quarantined", reason=entry.reason)
            return self._info(entry)
        self._emit(entry, "module_staged", state="staged")
        return self._info(entry)

    def _dependency_ready(self, entry, permissions, stack):
        for dependency_id in entry.spec.requires:
            if dependency_id in stack or dependency_id == entry.spec.module_id:
                entry.reason = "dependency_cycle:" + dependency_id
                self._emit(entry, "module_failed", state="failed", reason=entry.reason)
                return False
            dependency = self._entries.get(dependency_id)
            if dependency is None:
                entry.reason = "missing_dependency:" + dependency_id
                self._emit(entry, "module_pending", state="pending", reason=entry.reason)
                return False
            if dependency.state != "active":
                if dependency.state in ("discovered", "staged", "pending", "dormant", "unplugged"):
                    if dependency.spec.auto_plug and (
                            dependency.requested or dependency.state in ("discovered", "staged")):
                        self._plug(dependency_id, permissions, stack)
                if dependency.state != "active":
                    entry.reason = "dependency_unavailable:" + dependency_id
                    self._emit(entry, "module_pending", state="pending", reason=entry.reason)
                    return False
        return True

    def plug(self, module_id, *, permissions=()):
        return self._plug(module_id, permissions, ())

    def _plug(self, module_id, permissions, stack):
        entry = self._entries.get(module_id)
        if entry is None:
            raise KeyError("unknown module")
        if entry.state == "active":
            entry.requested = True
            return self._info(entry)
        if entry.state == "retired":
            raise RuntimeError("module is retired")
        if entry.state == "quarantined":
            raise RuntimeError("module is quarantined")
        if entry.state in ("loading", "unloading"):
            raise RuntimeError("module lifecycle transition is already running")
        if module_id in stack:
            entry.reason = "dependency_cycle:" + module_id
            self._emit(entry, "module_failed", state="failed", reason=entry.reason)
            raise RuntimeError("module dependency cycle")
        if permissions:
            entry.granted_permissions = names(permissions)
        elif entry.granted_permissions:
            permissions = entry.granted_permissions
        entry.requested = True
        self._emit(entry, "module_plug_requested")
        staged = self.stage(module_id, permissions=permissions)
        if staged.state == "quarantined":
            raise PermissionError(staged.reason)
        if not self._dependency_ready(entry, permissions, stack + (module_id,)):
            return self._info(entry)
        if self.registry is None and entry.spec.tools:
            entry.reason = "missing_tool_registry"
            self._emit(entry, "module_failed", state="failed", reason=entry.reason)
            raise RuntimeError("a tool registry is required for tool modules")
        if self.axis_catalog is None and entry.spec.axes:
            entry.reason = "missing_axis_catalog"
            self._emit(entry, "module_failed", state="failed", reason=entry.reason)
            raise RuntimeError("an axis catalog is required for axis modules")
        self._emit(entry, "module_plugged", state="plugged")
        self._emit(entry, "module_loading", state="loading")
        registered = []
        registered_axes = []
        try:
            for axis in entry.spec.axes:
                self.axis_catalog.register(axis, owner=entry.spec.module_id)
                registered_axes.append(axis.key)
            for tool in entry.spec.tools:
                self.registry.register(tool, entry.handlers[tool.tool_id], owner=entry.spec.module_id)
                registered.append(tool.tool_id)
            entry.active_tools = tuple(registered)
            entry.active_axes = tuple(registered_axes)
            entry.reason = None
            self._emit(entry, "module_active", state="active")
            self._wake_dependents(entry.spec.module_id, permissions)
        except Exception as error:
            for tool_id in reversed(registered):
                self.registry.unregister(tool_id, owner=entry.spec.module_id)
            for axis_key in reversed(registered_axes):
                self.axis_catalog.unregister(axis_key, owner=entry.spec.module_id)
            entry.active_tools = ()
            entry.active_axes = ()
            entry.reason = "load_failed"
            self._emit(entry, "module_failed", state="failed", reason=entry.reason)
            raise RuntimeError("module activation failed") from error
        return self._info(entry)

    def _active_dependents(self, module_id):
        return [entry for entry in self._entries.values()
                if module_id in entry.spec.requires and entry.state == "active"]

    def _wake_dependents(self, module_id, permissions):
        for dependent in tuple(self._entries.values()):
            if (module_id not in dependent.spec.requires or dependent.state != "pending"
                    or not dependent.requested or not dependent.spec.auto_plug):
                continue
            try:
                self._plug(dependent.spec.module_id, permissions, ())
            except Exception:
                pass

    def _detach(self, entry, target, reason, *, requested=False):
        if entry.state == "active":
            self._emit(entry, "module_unload_requested")
            self._emit(entry, "module_unloading", state="unloading", reason=reason)
            cleanup_failed = False
            if entry.cleanup is not None:
                try:
                    # A module disposer runs while its own contributions are
                    # still visible.  This mirrors Cordis effect teardown and
                    # lets cleanup finish dependent work before unregistering.
                    entry.cleanup()
                except Exception:
                    cleanup_failed = True
                    entry.reason = "cleanup_failed"
                    self._emit(entry, "module_cleanup_failed", reason=entry.reason)
            for tool_id in reversed(entry.active_tools):
                if self.registry is not None:
                    self.registry.unregister(tool_id, owner=entry.spec.module_id)
            for axis_key in reversed(entry.active_axes):
                if self.axis_catalog is not None:
                    self.axis_catalog.unregister(axis_key, owner=entry.spec.module_id)
            entry.active_tools = ()
            entry.active_axes = ()
            entry.requested = requested
            if not cleanup_failed and entry.reason == "cleanup_failed":
                entry.reason = None
            self._emit(entry, "module_detached", state=target, reason=reason)
            return
        entry.requested = requested
        if entry.state != target:
            self._emit(entry, "module_detached", state=target, reason=reason)

    def _suspend(self, entry, reason):
        for dependent in self._active_dependents(entry.spec.module_id):
            self._suspend(dependent, "dependency_unavailable:" + entry.spec.module_id)
        self._detach(entry, "pending", reason, requested=True)

    def unplug(self, module_id, *, reason="manual", recursive=True):
        entry = self._entries.get(module_id)
        if entry is None:
            raise KeyError("unknown module")
        dependents = self._active_dependents(module_id)
        if dependents and not recursive:
            raise RuntimeError("active dependents prevent module unload")
        for dependent in dependents:
            self._suspend(dependent, "dependency_unavailable:" + module_id)
        entry.requested = False
        self._detach(entry, "unplugged", reason, requested=False)
        self.refresh()
        return self._info(entry)

    def sleep(self, module_id, *, reason="dormant"):
        entry = self._entries.get(module_id)
        if entry is None:
            raise KeyError("unknown module")
        for dependent in self._active_dependents(module_id):
            self._suspend(dependent, "dependency_dormant:" + module_id)
        self._detach(entry, "dormant", reason, requested=False)
        return self._info(entry)

    def quarantine(self, module_id, *, reason="manual"):
        entry = self._entries.get(module_id)
        if entry is None:
            raise KeyError("unknown module")
        for dependent in self._active_dependents(module_id):
            self._suspend(dependent, "dependency_quarantined:" + module_id)
        self._detach(entry, "quarantined", reason, requested=False)
        entry.reason = reason
        return self._info(entry)

    def recover(self, module_id, *, permissions=()):
        entry = self._entries.get(module_id)
        if entry is None:
            raise KeyError("unknown module")
        if entry.state not in ("quarantined", "failed"):
            return self._info(entry)
        entry.reason = None
        entry.requested = True
        self._emit(entry, "module_recovered", state="discovered")
        return self._plug(module_id, permissions, ())

    def retire(self, module_id, *, reason="retired"):
        entry = self._entries.get(module_id)
        if entry is None:
            raise KeyError("unknown module")
        if entry.state == "active":
            self.unplug(module_id, reason=reason)
        entry.requested = False
        self._emit(entry, "module_retired", state="retired", reason=reason)
        return self._info(entry)

    def _refresh_pending(self, permissions=()):
        changed = True
        while changed:
            changed = False
            for entry in tuple(self._entries.values()):
                if not entry.requested or entry.state != "pending" or not entry.spec.auto_plug:
                    continue
                before = entry.state
                try:
                    self._plug(entry.spec.module_id,
                               permissions or entry.granted_permissions, ())
                except Exception:
                    pass
                changed = changed or before != entry.state

    def refresh(self, *, permissions=()):
        """Wake requested pending modules after a dependency becomes active."""
        for entry in tuple(self._entries.values()):
            if entry.requested and entry.state == "pending" and entry.spec.auto_plug:
                try:
                    self._plug(entry.spec.module_id,
                               permissions or entry.granted_permissions, ())
                except Exception:
                    pass
        self._refresh_pending(permissions)
        return self.describe()

    def _candidates_for_tool(self, tool_id):
        entries = [entry for entry in self._entries.values()
                   if any(tool.tool_id == tool_id for tool in entry.spec.tools)
                   and entry.state != "retired"]
        return tuple(sorted(entries, key=lambda entry: (
            entry.state != "active", -entry.spec.priority, entry.spec.module_id, entry.spec.version)))

    def ensure_tool(self, tool_id, *, permissions=()):
        """Auto-plug the best discovered module that contributes ``tool_id``."""
        candidates = self._candidates_for_tool(tool_id)
        if not candidates:
            raise KeyError("no module provides tool")
        failures = []
        for entry in candidates:
            if entry.state == "active":
                return self._info(entry)
            if not entry.spec.auto_plug:
                continue
            try:
                info = self._plug(entry.spec.module_id, permissions, ())
            except (PermissionError, RuntimeError, ValueError) as error:
                failures.append(error)
                continue
            if info.state == "active":
                return info
        if failures:
            raise RuntimeError("no module could provide the requested tool") from failures[-1]
        raise RuntimeError("requested tool is pending on an unavailable module")

    def ensure_capability(self, capability, *, permissions=()):
        name(capability)
        entries = tuple(sorted((entry for entry in self._entries.values()
                                if capability in entry.spec.provides and entry.state != "retired"),
                               key=lambda entry: (entry.state != "active", -entry.spec.priority,
                                                  entry.spec.module_id, entry.spec.version)))
        if not entries:
            raise KeyError("no module provides capability")
        for entry in entries:
            if entry.state == "active":
                return self._info(entry)
            if entry.spec.auto_plug:
                info = self._plug(entry.spec.module_id, permissions, ())
                if info.state == "active":
                    return info
        raise RuntimeError("requested capability is pending on an unavailable module")

    def reload(self, module_id, spec, handlers=None, cleanup=None, *, permissions=()):
        """Hot-replace a module and restore the previous implementation on failure."""
        current = self._entries.get(module_id)
        if current is None:
            raise KeyError("unknown module")
        if spec.module_id != module_id:
            raise ValueError("replacement module id must match the current module")
        handlers = self._validate_registration(spec, handlers)
        old = _ModuleEntry(current.spec, dict(current.handlers), current.cleanup,
                           current.state, current.requested, current.reason,
                           current.active_tools, current.active_axes,
                           current.granted_permissions)
        was_active = current.state == "active"
        if was_active:
            self._suspend(current, "reload")
        self._entries[module_id] = _ModuleEntry(spec, handlers, cleanup,
                                                requested=old.requested,
                                                granted_permissions=old.granted_permissions)
        replacement = self._entries[module_id]
        self._emit(replacement, "module_reload_candidate", state="discovered")
        try:
            if was_active or old.requested:
                info = self._plug(module_id, permissions, ())
                if was_active and info.state != "active":
                    raise RuntimeError("replacement module did not activate")
            else:
                info = self._info(replacement)
            self._emit(replacement, "module_reloaded")
            return info
        except Exception as error:
            if replacement.state == "active":
                self._detach(replacement, "unplugged", "reload_failed", requested=False)
            restored = _ModuleEntry(old.spec, old.handlers, old.cleanup,
                                    requested=old.requested, reason=old.reason,
                                    granted_permissions=old.granted_permissions)
            self._entries[module_id] = restored
            self._emit(restored, "module_restore", state="discovered", reason="reload_failed")
            if was_active or old.requested:
                try:
                    self._plug(module_id, permissions, ())
                except Exception:
                    restored.reason = "restore_failed"
                    self._emit(restored, "module_restore_failed", state="quarantined",
                               reason=restored.reason)
            raise RuntimeError("module replacement failed") from error


class AgentRuntime:
    """Small state machine for read-only proposals and deterministic replay."""

    def __init__(self, task, registry, *, permissions=(), modules=None):
        if not isinstance(task, AgentTask):
            raise TypeError("task must be an AgentTask")
        if not isinstance(registry, ReadOnlyToolRegistry):
            raise TypeError("registry must be a ReadOnlyToolRegistry")
        if modules is not None and not isinstance(modules, DynamicModuleManager):
            raise TypeError("modules must be a DynamicModuleManager or None")
        granted = names(permissions)
        if not set(granted).issubset(task.permissions):
            raise ValueError("runtime permissions must be declared by the task")
        self.registry = registry
        self.permissions = granted
        self.modules = modules
        if self.modules is not None:
            self.modules.bind_registry(registry)
        self._module_event_cursor = len(self.modules.events) if self.modules is not None else 0
        self.state = AgentState(task)

    def _event(self, kind, phase, payload, action_id=None):
        return AgentEvent(len(self.state.events), self.state.task.task_id, kind,
                          phase, payload, action_id)

    def _sync_module_events(self, phase):
        if self.modules is None:
            return
        events = self.modules.events
        for event in events[self._module_event_cursor:]:
            payload = {"module_id": event.module_id, "version": event.version,
                       "state": event.state, "reason": event.reason,
                       "generation": event.generation}
            self.state = replace(
                self.state,
                events=self.state.events + (self._event("module_" + event.kind, phase, payload),),
            )
        self._module_event_cursor = len(events)

    def propose(self, proposal):
        if not isinstance(proposal, ActionProposal):
            raise TypeError("proposal must be an ActionProposal")
        if proposal.task_id != self.state.task.task_id:
            raise ValueError("proposal belongs to another task")
        try:
            self.registry.spec(proposal.tool_id)
        except KeyError as error:
            if self.modules is None:
                raise ValueError("proposal references an unknown tool") from error
            try:
                self.modules.ensure_tool(proposal.tool_id, permissions=self.permissions)
            except (KeyError, PermissionError, RuntimeError) as module_error:
                raise ValueError("proposal references an unavailable tool") from module_error
            self._sync_module_events("authorize")
        if self.state.phase not in ("understand", "plan", "authorize", "revise", "verify"):
            raise RuntimeError("agent is not accepting proposals in the current phase")
        if any(x.action_id == proposal.action_id for x in self.state.pending + self.state.results):
            raise ValueError("action_id is already present in this task")
        if proposal.tool_generation is None:
            proposal = replace(proposal, tool_generation=self.registry.binding_generation(proposal.tool_id))
        event = self._event("action_proposed", "authorize",
                            {"tool_id": proposal.tool_id,
                             "tool_generation": proposal.tool_generation}, proposal.action_id)
        self.state = replace(self.state, phase="authorize",
                             pending=self.state.pending + (proposal,),
                             events=self.state.events + (event,))
        return self.state

    def execute(self, action_id):
        if not isinstance(action_id, str) or not action_id.strip():
            raise ValueError("action_id must be non-empty text")
        proposal = next((x for x in self.state.pending if x.action_id == action_id), None)
        if proposal is None:
            raise KeyError("unknown pending action")
        self._sync_module_events("act")
        remaining = None if self.state.task.budget is None else self.state.task.budget - self.state.spent
        result = self.registry.execute(proposal, permissions=self.permissions, remaining=remaining,
                                       expected_generation=proposal.tool_generation)
        phase = "verify" if result.status == "completed" else "pause" if result.status == "blocked" else "fail"
        event = self._event("action_result", phase,
                            {"status": result.status, "error": result.error,
                             "replayed": result.replayed, "tool_id": result.tool_id}, action_id)
        pending = tuple(x for x in self.state.pending if x.action_id != action_id)
        self.state = replace(self.state, phase=phase, spent=self.state.spent + result.actual_cost,
                             pending=pending, results=self.state.results + (result,),
                             events=self.state.events + (event,))
        return result

    def accept(self, action_id):
        result = next((x for x in self.state.results if x.action_id == action_id), None)
        if result is None or result.status != "completed":
            raise ValueError("only a completed result can be accepted")
        event = self._event("result_accepted", "accepted", {}, action_id)
        self.state = replace(self.state, phase="accepted", events=self.state.events + (event,))
        return self.state
