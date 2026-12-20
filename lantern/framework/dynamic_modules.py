"""DSH-style dynamic capability and Lantern catalog lifecycle."""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Callable, Mapping

from ..core import Axis
from .agent_contracts import (DynamicModuleInfo, DynamicModuleSnapshot, DynamicModuleSpec,
                              ModuleEvent, Rule, _MODULE_STATES)
from .contracts import name, names
from .tool_runtime import ReadOnlyToolRegistry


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
    active_rules: tuple[str, ...] = ()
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

    def compile_lantern(self, *, version, rules=(), axes=None):
        """Compile active axis contributions into an immutable Lantern domain.

        The returned domain captures the current catalog.  Later plug or
        unplug operations do not mutate it.  Its version carries both the
        caller's domain label and the catalog generation for memory and replay
        guards.
        """
        from .engine import Lantern

        name(version)
        if axes is None:
            selected = self.describe()
        else:
            keys = names(axes)
            selected = tuple(self.axis(key) for key in keys)
        snapshot_version = f"{version}@axes-{self._generation}"
        return Lantern(selected, rules, version=snapshot_version)

    def binding_generation(self, axis_key):
        name(axis_key)
        return self._generations.get(axis_key, 0)

    def owner(self, axis_key):
        name(axis_key)
        return self._owners.get(axis_key)


class DynamicRuleCatalog:
    """Owner-aware rule registrations contributed by dynamic modules."""

    def __init__(self):
        self._rules: dict[str, Rule] = {}
        self._owners: dict[str, str | None] = {}
        self._generations: dict[str, int] = {}
        self._generation = 0

    @property
    def generation(self):
        return self._generation

    def register(self, rule, *, owner=None):
        if not isinstance(rule, Rule):
            raise TypeError("rule must be a Rule")
        name(rule.key)
        if owner is not None:
            name(owner)
        if rule.key in self._rules:
            raise ValueError("rule key is already registered")
        self._rules[rule.key] = rule
        self._owners[rule.key] = owner
        self._generations[rule.key] = self._generations.get(rule.key, 0) + 1
        self._generation += 1
        return rule

    def unregister(self, rule_key, *, owner=None):
        name(rule_key)
        if rule_key not in self._rules:
            return False
        if owner is not None and self._owners.get(rule_key) != owner:
            return False
        self._rules.pop(rule_key, None)
        self._owners.pop(rule_key, None)
        self._generations[rule_key] = self._generations.get(rule_key, 0) + 1
        self._generation += 1
        return True

    def rule(self, rule_key):
        name(rule_key)
        try:
            return self._rules[rule_key]
        except KeyError as error:
            raise KeyError("unknown rule") from error

    def describe(self):
        return tuple(self._rules[key] for key in sorted(self._rules))

    def binding_generation(self, rule_key):
        name(rule_key)
        return self._generations.get(rule_key, 0)

    def owner(self, rule_key):
        name(rule_key)
        return self._owners.get(rule_key)


class DynamicModuleManager:
    """Manage DSH-style dynamic capabilities for an Agent runtime.

    This is a protocol-level integration with DSH's Cordis lifecycle.  A
    module owns every registration it makes, dependencies can leave a module
    pending, and unloading first removes dependents before running the module's
    cleanup callback.  The manager is intentionally limited to read-only tool,
    axis and rule contributions.  Memory and validator packages can still
    advertise themselves through ``provides`` and attach their own consumers
    later.
    """

    def __init__(self, registry=None, axis_catalog=None, rule_catalog=None):
        if registry is not None and not isinstance(registry, ReadOnlyToolRegistry):
            raise TypeError("module registry must be a ReadOnlyToolRegistry or None")
        if axis_catalog is not None and not isinstance(axis_catalog, DynamicAxisCatalog):
            raise TypeError("axis_catalog must be a DynamicAxisCatalog or None")
        if rule_catalog is not None and not isinstance(rule_catalog, DynamicRuleCatalog):
            raise TypeError("rule_catalog must be a DynamicRuleCatalog or None")
        self.registry = registry
        self.axis_catalog = axis_catalog
        self.rule_catalog = rule_catalog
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

    def bind_rule_catalog(self, rule_catalog):
        if not isinstance(rule_catalog, DynamicRuleCatalog):
            raise TypeError("rule_catalog must be a DynamicRuleCatalog")
        if self.rule_catalog is not None and self.rule_catalog is not rule_catalog:
            raise ValueError("module manager is already bound to another rule catalog")
        self.rule_catalog = rule_catalog
        return rule_catalog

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
                                 entry.reason, entry.active_tools, entry.active_axes,
                                 entry.active_rules)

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
        rules = tuple(sorted({rule.key for entry in self._entries.values()
                              if entry.state == "active" for rule in entry.spec.rules}))
        return DynamicModuleSnapshot(
            self._generation, active, capabilities, axes, rules,
            self.axis_catalog.generation if self.axis_catalog is not None else 0,
            self.rule_catalog.generation if self.rule_catalog is not None else 0,
        )

    def export_state(self):
        """Export public module state without handlers or executable rules."""
        modules = []
        for entry in self._entries.values():
            modules.append({
                "module_id": entry.spec.module_id,
                "version": entry.spec.version,
                "state": entry.state,
                "requested": entry.requested,
                "reason": entry.reason,
                "granted_permissions": entry.granted_permissions,
                "active_tools": entry.active_tools,
                "active_axes": entry.active_axes,
                "active_rules": entry.active_rules,
            })
        return {
            "generation": self._generation,
            "modules": tuple(modules),
            "events": tuple(event.to_dict() for event in self._events),
        }

    def restore_state(self, payload, *, permissions=()):
        """Revalidate and restore a previously exported module lifecycle.

        Module specs and private handlers must already be discovered on this
        manager.  Activation is performed through the normal lifecycle, so a
        changed dependency, permission or registration cannot be bypassed by
        the serialized state.
        """
        if not isinstance(payload, Mapping):
            raise TypeError("module state payload must be a mapping")
        if set(payload) != {"generation", "modules", "events"}:
            raise ValueError("module state payload has an unexpected shape")
        if type(payload["generation"]) is not int or payload["generation"] < 0:
            raise ValueError("module state generation must be a non-negative integer")
        rows = payload["modules"]
        if not isinstance(rows, (tuple, list)):
            raise TypeError("module state modules must be a sequence")
        if not isinstance(payload["events"], (tuple, list)):
            raise TypeError("module state events must be a sequence")
        if any(not isinstance(event, Mapping) for event in payload["events"]):
            raise TypeError("module state events must be mappings")
        expected = {"module_id", "version", "state", "requested", "reason",
                    "granted_permissions", "active_tools", "active_axes", "active_rules"}
        normalized = {}
        for row in rows:
            if not isinstance(row, Mapping) or set(row) != expected:
                raise ValueError("module state row has an unexpected shape")
            module_id = row["module_id"]
            name(module_id)
            if module_id in normalized:
                raise ValueError("module state cannot repeat a module")
            entry = self._entries.get(module_id)
            if entry is None:
                raise KeyError("module state references an unknown module")
            if row["version"] != entry.spec.version:
                raise ValueError("module state version does not match the discovered module")
            if row["state"] not in _MODULE_STATES:
                raise ValueError("module state contains an unknown lifecycle state")
            if row["state"] in ("plugged", "loading", "unloading"):
                raise ValueError("transient module states cannot be restored")
            if type(row["requested"]) is not bool:
                raise TypeError("module requested state must be a boolean")
            if row["reason"] is not None and (not isinstance(row["reason"], str)
                                               or not row["reason"].strip()):
                raise ValueError("module restore reason must be non-empty text")
            for key in ("granted_permissions", "active_tools", "active_axes", "active_rules"):
                if not isinstance(row[key], (tuple, list)):
                    raise TypeError(f"module state {key} must be a sequence")
                try:
                    names(row[key])
                except (TypeError, ValueError) as error:
                    raise ValueError(f"module state {key} contains invalid names") from error
            expected_tools = tuple(sorted(tool.tool_id for tool in entry.spec.tools))
            expected_axes = tuple(sorted(axis.key for axis in entry.spec.axes))
            expected_rules = tuple(sorted(rule.key for rule in entry.spec.rules))
            active_values = tuple(sorted(row["active_tools"])), tuple(sorted(row["active_axes"])), tuple(sorted(row["active_rules"]))
            if row["state"] == "active":
                if active_values != (expected_tools, expected_axes, expected_rules):
                    raise ValueError("active module state does not match its discovered contributions")
            elif any(active_values):
                raise ValueError("inactive module state cannot retain active contributions")
            normalized[module_id] = row
        if set(normalized) != set(self._entries):
            raise ValueError("module state must describe every discovered module")
        self._validate_exported_events(payload["events"], payload["generation"])
        if any(entry.state == "active" for entry in self._entries.values()):
            raise RuntimeError("module state can only be restored before activation")
        granted = names(permissions)
        started = []
        try:
            for module_id in sorted(normalized):
                row = normalized[module_id]
                entry = self._entries[module_id]
                entry.granted_permissions = names(row["granted_permissions"])
                target = row["state"]
                if target in ("active", "pending"):
                    info = self._plug(module_id, granted or entry.granted_permissions, ())
                    if info.state == "active":
                        started.append(module_id)
                    if target == "active" and info.state != "active":
                        raise RuntimeError("restored active module did not activate")
                elif target == "dormant":
                    entry.requested = False
                    entry.reason = row["reason"]
                    self._emit(entry, "module_state_restored", state="dormant",
                               reason=entry.reason or "restored")
                elif target == "quarantined":
                    entry.requested = False
                    entry.reason = row["reason"] or "restored_quarantine"
                    self._emit(entry, "module_state_restored", state="quarantined",
                               reason=entry.reason)
                elif target == "failed":
                    entry.requested = False
                    entry.reason = row["reason"] or "restored_failure"
                    self._emit(entry, "module_state_restored", state="failed",
                               reason=entry.reason)
                elif target == "retired":
                    entry.requested = False
                    self._emit(entry, "module_state_restored", state="retired",
                               reason=row["reason"] or "restored")
                else:
                    entry.requested = row["requested"]
                    entry.reason = row["reason"]
                    self._emit(entry, "module_state_restored", state=target,
                               reason=entry.reason)
        except Exception:
            for module_id in reversed(started):
                if self._entries[module_id].state == "active":
                    self.unplug(module_id, reason="restore_failed")
            raise
        self.refresh(permissions=granted)
        return self.snapshot()

    def _validate_exported_events(self, events, generation):
        """Validate event history without importing it into the live manager."""
        expected = {"sequence", "module_id", "version", "kind", "state",
                    "previous_state", "reason", "generation"}
        current = {}
        last_generation = 0
        for sequence, raw in enumerate(events):
            if set(raw) != expected:
                raise ValueError("module event has an unexpected shape")
            try:
                event = ModuleEvent(**dict(raw))
            except (TypeError, ValueError) as error:
                raise ValueError("module event is invalid") from error
            if event.sequence != sequence:
                raise ValueError("module event sequence is not contiguous")
            if event.module_id not in self._entries:
                raise KeyError("module event references an unknown module")
            if event.generation < last_generation:
                raise ValueError("module event generations must be monotonic")
            previous = current.get(event.module_id)
            if previous is None:
                if event.state != "discovered" or event.previous_state != "discovered":
                    raise ValueError("module event history must start at discovered")
            elif previous[0] != event.version:
                if event.state != "discovered" or event.previous_state != "discovered":
                    raise ValueError("module version changes must restart at discovered")
            elif event.previous_state != previous[1]:
                raise ValueError("module event previous state does not match history")
            current[event.module_id] = (event.version, event.state)
            last_generation = event.generation
        if events and last_generation != generation:
            raise ValueError("module event generation does not match module state")
        if not events and generation != 0:
            raise ValueError("module state with a non-zero generation needs events")

    def compile_lantern(self, *, version, rules=(), axes=None):
        """Compile active module-owned axes and rules into a domain snapshot."""
        if self.axis_catalog is None:
            raise RuntimeError("an axis catalog is required to compile a Lantern domain")
        name(version)
        from .engine import Lantern

        if axes is None:
            selected = self.axis_catalog.describe()
        else:
            selected = tuple(self.axis_catalog.axis(key) for key in names(axes))
        if self.rule_catalog is None:
            if any(entry.state == "active" and entry.spec.rules for entry in self._entries.values()):
                raise RuntimeError("a rule catalog is required to compile module rules")
            selected_rules = tuple(rules)
        else:
            selected_rules = self.rule_catalog.describe() + tuple(rules)
        snapshot_version = f"{version}@modules-{self._generation}.axes-{self.axis_catalog.generation}"
        if self.rule_catalog is not None:
            snapshot_version += f".rules-{self.rule_catalog.generation}"
        return Lantern(selected, selected_rules, version=snapshot_version)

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
        if self.rule_catalog is None and entry.spec.rules:
            entry.reason = "missing_rule_catalog"
            self._emit(entry, "module_failed", state="failed", reason=entry.reason)
            raise RuntimeError("a rule catalog is required for rule modules")
        self._emit(entry, "module_plugged", state="plugged")
        self._emit(entry, "module_loading", state="loading")
        registered = []
        registered_axes = []
        registered_rules = []
        try:
            for axis in entry.spec.axes:
                self.axis_catalog.register(axis, owner=entry.spec.module_id)
                registered_axes.append(axis.key)
            for rule in entry.spec.rules:
                self.rule_catalog.register(rule, owner=entry.spec.module_id)
                registered_rules.append(rule.key)
            for tool in entry.spec.tools:
                self.registry.register(tool, entry.handlers[tool.tool_id], owner=entry.spec.module_id)
                registered.append(tool.tool_id)
            entry.active_tools = tuple(registered)
            entry.active_axes = tuple(registered_axes)
            entry.active_rules = tuple(registered_rules)
            entry.reason = None
            self._emit(entry, "module_active", state="active")
            self._wake_dependents(entry.spec.module_id, permissions)
        except Exception as error:
            for tool_id in reversed(registered):
                self.registry.unregister(tool_id, owner=entry.spec.module_id)
            for rule_key in reversed(registered_rules):
                self.rule_catalog.unregister(rule_key, owner=entry.spec.module_id)
            for axis_key in reversed(registered_axes):
                self.axis_catalog.unregister(axis_key, owner=entry.spec.module_id)
            entry.active_tools = ()
            entry.active_axes = ()
            entry.active_rules = ()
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
            for rule_key in reversed(entry.active_rules):
                if self.rule_catalog is not None:
                    self.rule_catalog.unregister(rule_key, owner=entry.spec.module_id)
            entry.active_tools = ()
            entry.active_axes = ()
            entry.active_rules = ()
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

    def ensure_axis(self, axis_key, *, permissions=()):
        """Auto-plug the best discovered module that contributes an axis."""
        name(axis_key)
        if self.axis_catalog is None:
            raise RuntimeError("an axis catalog is required to activate axes")
        entries = tuple(sorted((entry for entry in self._entries.values()
                                if any(axis.key == axis_key for axis in entry.spec.axes)
                                and entry.state != "retired"),
                               key=lambda entry: (entry.state != "active", -entry.spec.priority,
                                                  entry.spec.module_id, entry.spec.version)))
        if not entries:
            raise KeyError("no module provides axis")
        failures = []
        for entry in entries:
            if entry.state == "active":
                if axis_key in entry.active_axes:
                    return self._info(entry)
                continue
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
            raise RuntimeError("no module could provide the requested axis") from failures[-1]
        raise RuntimeError("requested axis is pending on an unavailable module")

    def reload(self, module_id, spec, handlers=None, cleanup=None, *, permissions=()):
        """Hot-replace a module and restore the previous implementation on failure."""
        current = self._entries.get(module_id)
        if current is None:
            raise KeyError("unknown module")
        if spec.module_id != module_id:
            raise ValueError("replacement module id must match the current module")
        handlers = self._validate_registration(spec, handlers)
        old = _ModuleEntry(
            current.spec, dict(current.handlers), current.cleanup,
            current.state, current.requested, current.reason,
            current.active_tools, current.active_axes, current.active_rules,
            current.granted_permissions,
        )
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
            restored = _ModuleEntry(
                old.spec, old.handlers, old.cleanup,
                requested=old.requested, reason=old.reason,
                granted_permissions=old.granted_permissions,
            )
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


