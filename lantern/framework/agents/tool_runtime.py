"""Read-only tools and deterministic action replay for an Agent."""

from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
import json

from .agent_contracts import ActionProposal, ActionResult, ToolSpec, _canonical
from ..contracts import name, names
from .tool_schema import validate_value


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
        if validate_value(proposal.arguments, spec.input_schema):
            return ActionResult(proposal.action_id, "blocked", error="input_schema_failed",
                                tool_id=spec.tool_id, tool_version=spec.version,
                                tool_generation=current_generation)
        signature = self._signature(proposal, spec)
        if signature in self._cache:
            return replace(self._cache[signature], action_id=proposal.action_id, replayed=True)
        try:
            output = self._handlers[spec.tool_id](dict(proposal.arguments))
            if validate_value(output, spec.output_schema):
                result = ActionResult(proposal.action_id, "failed",
                                      error="output_schema_failed", actual_cost=spec.cost,
                                      reversible=spec.reversible, tool_id=spec.tool_id,
                                      tool_version=spec.version,
                                      tool_generation=current_generation)
            else:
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


