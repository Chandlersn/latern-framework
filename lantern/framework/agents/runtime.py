"""Agent state machine and the Lantern projection bridge."""

from __future__ import annotations

from dataclasses import replace
import hashlib
import json

from .agent_contracts import (ActionProposal, AgentEvent, AgentState, AgentTask,
                              DerivedClaim, EvidenceRecord, ProjectionRecord)
from ..contracts import Limits, Task, fingerprint, names
from .dynamic_modules import DynamicModuleManager
from . import projection_proof as proof
from .tool_runtime import ReadOnlyToolRegistry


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

    def export_state(self):
        """Return the JSON-compatible public state of this runtime."""
        return self.state.to_dict()

    def export_bundle(self):
        """Export Agent state together with the public module lifecycle state."""
        return {
            "agent": self.export_state(),
            "modules": self.modules.export_state() if self.modules is not None else None,
        }

    def save_bundle(self, store, key):
        """Persist one runtime bundle through a :class:`JsonStateStore`."""
        from .state_store import JsonStateStore

        if not isinstance(store, JsonStateStore):
            raise TypeError("runtime bundle store must be a JsonStateStore")
        return store.save(key, self.export_bundle())

    def restore_state(self, payload):
        """Restore a state export while keeping this runtime's private handlers."""
        restored = AgentState.from_dict(payload, task=self.state.task)
        self.state = restored
        self._module_event_cursor = len(self.modules.events) if self.modules is not None else 0
        return restored

    def restore_bundle(self, payload):
        """Restore Agent and module state through their normal validation paths."""
        from collections.abc import Mapping

        if not isinstance(payload, Mapping) or set(payload) != {"agent", "modules"}:
            raise ValueError("runtime bundle has an unexpected shape")
        restored = AgentState.from_dict(payload["agent"], task=self.state.task)
        module_payload = payload["modules"]
        if module_payload is None:
            if self.modules is not None:
                raise ValueError("runtime bundle has no module state")
        else:
            if self.modules is None:
                raise ValueError("runtime bundle requires a module manager")
            self.modules.restore_state(module_payload, permissions=self.permissions)
        self.state = restored
        self._module_event_cursor = len(self.modules.events) if self.modules is not None else 0
        return restored

    def restore_stored_bundle(self, store, key):
        """Load and restore one runtime bundle through a :class:`JsonStateStore`."""
        from .state_store import JsonStateStore

        if not isinstance(store, JsonStateStore):
            raise TypeError("runtime bundle store must be a JsonStateStore")
        return self.restore_bundle(store.load(key))

    @staticmethod
    def _result_digest(result):
        encoded = json.dumps(result.to_dict(), ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _cycle_record(cycle):
        selection = cycle.selection
        return {
            "number": cycle.number,
            "observed_axes": tuple(sorted(cycle.observed)),
            "projected": cycle.projected,
            "intersections": cycle.intersections,
            "proposals": tuple(proposal.rule for proposal in cycle.proposals),
            "reviews": tuple({
                "rule": review.proposal.rule,
                "status": review.status,
                "output": review.output,
                "reused": review.reused,
            } for review in cycle.reviews),
            "selection": None if selection is None else {
                "keys": selection.keys,
                "recipes": selection.recipes,
                "missing": selection.missing,
                "score": selection.score,
                "evaluated": selection.evaluated,
                "optimal": selection.optimal,
            },
            "restored": cycle.restored,
            "stop": cycle.stop,
            "cross_checks": cycle.cross_checks,
            "request_cost": cycle.request_cost,
            "request_optimal": cycle.request_optimal,
            "reused": cycle.reused,
        }

    def _projection_record(self, projection_task, domain, result, stale,
                           initial_snapshot, after_snapshot, projection_id,
                           evidence_refs=(), claim_refs=()):
        record = ProjectionRecord(
            projection_id=projection_id,
            task_id=self.state.task.task_id,
            subject=projection_task.subject,
            revision=projection_task.revision,
            domain_version=domain.version,
            status=result.status,
            answers=result.answers,
            missing=result.missing,
            needs=result.needs,
            spent=result.spent,
            stale=stale,
            result_digest=self._result_digest(result),
            cycles=tuple(self._cycle_record(cycle) for cycle in result.cycles),
            evidence_refs=evidence_refs,
            claim_refs=claim_refs,
            module_generation=(after_snapshot.generation if after_snapshot is not None else None),
            axis_generation=(after_snapshot.axis_generation if after_snapshot is not None else None),
            rule_generation=(after_snapshot.rule_generation if after_snapshot is not None else None),
            initial_module_generation=(initial_snapshot.generation
                                       if initial_snapshot is not None else None),
            initial_axis_generation=(initial_snapshot.axis_generation
                                     if initial_snapshot is not None else None),
            initial_rule_generation=(initial_snapshot.rule_generation
                                     if initial_snapshot is not None else None),
        )
        return record

    def _projection_evidence(self, projection_task, result, projection_id, stale, scope):
        """Materialize public evidence descriptions and derived answer claims."""
        source_scope = f"{projection_task.subject}@{projection_task.revision}"
        records = []
        seen = set()
        for cycle in result.cycles:
            for axis, observation in cycle.observed.items():
                evidence_id = f"{projection_id}/cycle-{cycle.number}/axis-{axis}"
                if evidence_id in seen:
                    continue
                seen.add(evidence_id)
                lifecycle = {
                    "known": "valid",
                    "unknown": "pending",
                    "conflict": "contradicted",
                    "outside": "superseded",
                }[observation.status]
                records.append(EvidenceRecord(
                    evidence_id=evidence_id,
                    task_id=self.state.task.task_id,
                    subject=projection_task.subject,
                    revision=projection_task.revision,
                    axis=axis,
                    status=observation.status,
                    value=observation.value,
                    source=observation.source,
                    source_id=proof.source_id(scope, observation.source),
                    source_scope=source_scope,
                    projection_id=projection_id,
                    lifecycle=lifecycle,
                ))
        paths = proof.supported_paths(result, records)
        claim_status = "stale" if stale else ("verified" if result.status == "resolved" else "candidate")
        claims = []
        for key, value in result.answers.items():
            evidence_refs, rule_refs = proof.dependencies(paths[key])
            claims.append(DerivedClaim(
                claim_id=f"{projection_id}/claim-{key}",
                task_id=self.state.task.task_id,
                subject=projection_task.subject,
                revision=projection_task.revision,
                projection_id=projection_id,
                key=key,
                value=value,
                status=claim_status,
                evidence_refs=evidence_refs,
                rule_refs=rule_refs,
                source_scope=source_scope,
                reason=None if claim_status == "verified" else result.status,
            ))
        return tuple(records), tuple(claims), paths

    def project(self, projection_task, *, domain=None, capabilities=(), axis_keys=None,
                rules=(), facts=None, reader=None, proposer=None, memory=None,
                limits=None, version=None, quality_store=None,
                include_unrated=True, minimum_axis_score=0.0, invocation_id=None,
                actor_id="local", material_version=None, documents_digest=None):
        """Run one Lantern projection inside the agent lifecycle.

        A dynamic module snapshot is taken after requested capabilities are
        awake and before the immutable domain is compiled.  If a reader or a
        callback changes the active module set while the projection is
        running, the result remains usable as an observation but is marked
        stale and the agent pauses for a fresh projection.  An optional
        quality store filters registered ineligible axes at compile time.
        """
        from ..contracts import Limits, Task
        from ..engine import Lantern

        if not isinstance(projection_task, Task):
            raise TypeError("projection_task must be a framework Task")
        if domain is not None and not isinstance(domain, Lantern):
            raise TypeError("domain must be a Lantern or None")
        if limits is None:
            limits = Limits()
        if not isinstance(limits, Limits):
            raise TypeError("limits must be a Limits")
        if self.state.phase not in ("understand", "plan", "authorize", "revise", "verify"):
            raise RuntimeError("agent is not accepting a projection in the current phase")

        requested_capabilities = names(capabilities)
        selected_axes = None if axis_keys is None else names(axis_keys)
        if domain is not None and (requested_capabilities or selected_axes is not None or rules
                                   or quality_store is not None):
            raise ValueError("an explicit domain cannot be combined with dynamic projection options")

        initial_snapshot = self.modules.snapshot() if self.modules is not None else None
        try:
            if domain is None:
                if self.modules is None:
                    raise RuntimeError("dynamic modules are required when no domain is supplied")
                for capability in requested_capabilities:
                    self.modules.ensure_capability(capability, permissions=self.permissions)
                if selected_axes is not None:
                    for axis_key in selected_axes:
                        self.modules.ensure_axis(axis_key, permissions=self.permissions)
                self._sync_module_events("plan")
                snapshot = self.modules.snapshot()
                domain = self.modules.compile_lantern(
                    version=version or f"agent-{self.state.task.task_id}-{projection_task.revision}",
                    rules=rules,
                    axes=selected_axes, quality_store=quality_store,
                    include_unrated=include_unrated,
                    minimum_axis_score=minimum_axis_score,
                )
            else:
                snapshot = self.modules.snapshot() if self.modules is not None else None
            scope = proof.identity(self.state.task, projection_task, domain.version,
                                   invocation_id=invocation_id, actor_id=actor_id,
                                   material_version=material_version)
            projection_id = proof.projection_id(scope)
            if any(e.payload.get("projection_id") == projection_id for e in self.state.events):
                raise ValueError("projection already recorded, reuse the existing bundle")
            digest = proof.input_digest(projection_task, domain, facts, documents_digest, memory, limits)
            result = domain.run(projection_task, facts, reader=reader, proposer=proposer,
                                memory=memory, limits=limits)
        except Exception:
            self._sync_module_events("fail")
            event = self._event("projection_failed", "fail",
                                {"domain_version": domain.version if domain is not None else None,
                                 "module_generation": (self.modules.generation
                                                        if self.modules is not None else None)})
            self.state = replace(self.state, phase="fail", events=self.state.events + (event,))
            raise

        after_snapshot = self.modules.snapshot() if self.modules is not None else None
        stale = snapshot is not None and after_snapshot != snapshot
        self._sync_module_events("verify" if not stale else "pause")
        if stale:
            phase = "pause"
        elif result.status == "resolved":
            phase = "verify"
        elif result.status in ("needs_evidence", "needs_confirmation"):
            phase = "ask_user"
        elif result.status == "no_candidate":
            phase = "revise"
        else:
            phase = "fail"
        evidence, claims, paths = self._projection_evidence(
            projection_task, result, projection_id, stale, scope)
        evidence_refs = tuple(record.evidence_id for record in evidence)
        claim_refs = tuple(claim.claim_id for claim in claims)
        payload = self._projection_record(
            projection_task, domain, result, stale, initial_snapshot, after_snapshot,
            projection_id=projection_id, evidence_refs=evidence_refs,
            claim_refs=claim_refs).to_dict()
        payload["projection_spent"] = payload["spent"]
        payload["evidence_refs"] = evidence_refs
        payload["claim_refs"] = claim_refs
        payload["domain_digest"] = proof.domain_digest(domain)
        payload["axis_digests"] = {r.axis: fingerprint(domain.axes[r.axis]) for r in evidence}
        payload["provenance"] = proof.seal(payload, scope, digest, paths, evidence, claims)
        event = self._event("projection_completed", phase, payload)
        self.state = replace(
            self.state,
            phase=phase,
            evidence=self.state.evidence + evidence,
            claims=self.state.claims + claims,
            events=self.state.events + (event,),
        )
        return result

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
