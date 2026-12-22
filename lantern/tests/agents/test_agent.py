"""The first runtime contracts are read-only, replayable and fail closed."""

import asyncio
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lantern import (ActionProposal, ActionResult, AgentRuntime, AgentTask, Axis, AxisQualityStore,
               DynamicAxisCatalog, DynamicModuleManager, DynamicModuleSpec, DynamicRuleCatalog, Principle,
               JsonStateStore, ProjectionRecord, ReadOnlyToolRegistry, Rule, Task, ToolSpec)
from lantern.framework import Observation


class AgentRuntimeTests(unittest.TestCase):
    def task(self, budget=5, permissions=("workspace.read",)):
        return AgentTask("task-1", "inspect the workspace", permissions=permissions, budget=budget)

    def registry(self, calls):
        registry = ReadOnlyToolRegistry()

        def list_files(arguments):
            calls.append(arguments)
            return {"files": ["README.md"]}

        registry.register(ToolSpec("workspace.list", "1", permissions=("workspace.read",)), list_files)
        return registry

    def proposal(self, action_id="action-1", task_id="task-1", cost=1):
        return ActionProposal(action_id, task_id, "workspace.list", {"path": "."},
                              "read the workspace", ("workspace.read",), estimated_cost=cost)

    def test_read_only_runtime_has_replayable_state_transitions(self):
        calls = []
        runtime = AgentRuntime(self.task(), self.registry(calls), permissions=("workspace.read",))
        runtime.propose(self.proposal())
        first = runtime.execute("action-1")
        self.assertEqual((first.status, first.replayed, runtime.state.phase),
                         ("completed", False, "verify"))
        self.assertEqual((first.tool_id, first.tool_version), ("workspace.list", "1"))
        runtime.accept("action-1")
        self.assertEqual(runtime.state.phase, "accepted")
        self.assertEqual(len(runtime.state.events), 3)
        self.assertEqual(json.loads(json.dumps(runtime.state.to_dict()))["task"]["task_id"], "task-1")

    def test_identical_calls_replay_without_invoking_the_handler_twice(self):
        calls = []
        runtime = AgentRuntime(self.task(), self.registry(calls), permissions=("workspace.read",))
        runtime.propose(self.proposal("one"))
        runtime.execute("one")
        runtime.state = runtime.state.__class__(runtime.state.task, "plan", runtime.state.spent,
                                                (), runtime.state.results, runtime.state.events)
        runtime.propose(self.proposal("two"))
        result = runtime.execute("two")
        self.assertTrue(result.replayed)
        self.assertEqual(len(calls), 1)

    def test_runtime_state_can_round_trip_and_resume_a_pending_action(self):
        calls = []
        runtime = AgentRuntime(self.task(), self.registry(calls), permissions=("workspace.read",))
        runtime.propose(self.proposal())
        payload = json.loads(json.dumps(runtime.export_state()))

        restored = AgentRuntime(self.task(), self.registry(calls), permissions=("workspace.read",))
        state = restored.restore_state(payload)
        self.assertEqual(state.to_dict(), runtime.state.to_dict())
        result = restored.execute("action-1")
        self.assertEqual((result.status, restored.state.phase), ("completed", "verify"))
        self.assertEqual(len(calls), 1)

    def test_runtime_bundle_restores_agent_and_dynamic_module_together(self):
        spec = DynamicModuleSpec(
            "workspace-module", "1", provides=("workspace.read",),
            tools=(ToolSpec("workspace.list", "1", permissions=("workspace.read",)),),
        )
        first_registry = ReadOnlyToolRegistry()
        first_manager = DynamicModuleManager(first_registry)
        first_manager.discover(spec, {"workspace.list": lambda arguments: {"path": arguments["path"]}})
        first = AgentRuntime(self.task(), first_registry,
                             permissions=("workspace.read",), modules=first_manager)
        first.propose(self.proposal())
        payload = json.loads(json.dumps(first.export_bundle()))

        second_registry = ReadOnlyToolRegistry()
        second_manager = DynamicModuleManager(second_registry)
        second_manager.discover(spec, {"workspace.list": lambda arguments: {"path": arguments["path"]}})
        second = AgentRuntime(self.task(), second_registry,
                              permissions=("workspace.read",), modules=second_manager)
        second.restore_bundle(payload)
        self.assertEqual(second_manager.info("workspace-module").state, "active")
        result = second.execute("action-1")
        self.assertEqual((result.status, result.output), ("completed", {"path": "."}))

    def test_runtime_bundle_uses_json_state_store_as_one_recovery_boundary(self):
        spec = DynamicModuleSpec(
            "workspace-module", "1", provides=("workspace.read",),
            tools=(ToolSpec("workspace.list", "1", permissions=("workspace.read",)),),
        )
        first_registry = ReadOnlyToolRegistry()
        first_manager = DynamicModuleManager(first_registry)
        first_manager.discover(spec, {"workspace.list": lambda arguments: {"path": arguments["path"]}})
        first = AgentRuntime(self.task(), first_registry,
                             permissions=("workspace.read",), modules=first_manager)
        first.propose(self.proposal())

        second_registry = ReadOnlyToolRegistry()
        second_manager = DynamicModuleManager(second_registry)
        second_manager.discover(spec, {"workspace.list": lambda arguments: {"path": arguments["path"]}})
        second = AgentRuntime(self.task(), second_registry,
                              permissions=("workspace.read",), modules=second_manager)
        with TemporaryDirectory() as directory:
            store = JsonStateStore(directory)
            target = first.save_bundle(store, "session")
            self.assertTrue(target.is_file())
            second.restore_stored_bundle(store, "session")
        self.assertEqual((second.state.phase, second_manager.info("workspace-module").state),
                         ("authorize", "active"))

    def test_runtime_state_restore_rejects_another_task_or_corrupt_event_sequence(self):
        runtime = AgentRuntime(self.task(), self.registry([]), permissions=("workspace.read",))
        runtime.propose(self.proposal())
        payload = runtime.export_state()
        other = AgentRuntime(AgentTask("other", "inspect", permissions=("workspace.read",)),
                             self.registry([]), permissions=("workspace.read",))
        with self.assertRaises(ValueError):
            other.restore_state(payload)
        corrupt = json.loads(json.dumps(payload))
        corrupt["events"][0]["sequence"] = 4
        with self.assertRaises(ValueError):
            runtime.restore_state(corrupt)

    def test_restored_pending_action_still_honors_an_unloaded_capability(self):
        registry = ReadOnlyToolRegistry()
        manager = DynamicModuleManager(registry)
        manager.discover(
            DynamicModuleSpec(
                "workspace-module", "1", provides=("workspace.read",),
                tools=(ToolSpec("workspace.list", "1", permissions=("workspace.read",)),),
            ),
            {"workspace.list": lambda arguments: {"path": arguments["path"]}},
        )
        runtime = AgentRuntime(self.task(), registry, permissions=("workspace.read",), modules=manager)
        runtime.propose(self.proposal())
        payload = json.loads(json.dumps(runtime.export_state()))
        manager.unplug("workspace-module")

        restored = AgentRuntime(self.task(), registry, permissions=("workspace.read",), modules=manager)
        restored.restore_state(payload)
        result = restored.execute("action-1")
        self.assertEqual((result.status, result.error), ("blocked", "capability_unavailable"))

    def test_dynamic_module_state_round_trip_revalidates_and_reactivates_a_module(self):
        spec = DynamicModuleSpec(
            "workspace-module", "1", provides=("workspace.read",),
            tools=(ToolSpec("workspace.list", "1", permissions=("workspace.read",)),),
        )
        first_registry = ReadOnlyToolRegistry()
        first = DynamicModuleManager(first_registry)
        first.discover(spec, {"workspace.list": lambda arguments: {"path": arguments["path"]}})
        first.ensure_tool("workspace.list", permissions=("workspace.read",))
        payload = json.loads(json.dumps(first.export_state()))

        second_registry = ReadOnlyToolRegistry()
        second = DynamicModuleManager(second_registry)
        second.discover(spec, {"workspace.list": lambda arguments: {"path": arguments["path"]}})
        snapshot = second.restore_state(payload, permissions=("workspace.read",))
        self.assertEqual((second.info("workspace-module").state, snapshot.active),
                         ("active", (("workspace-module", "1"),)))
        result = second_registry.execute(
            ActionProposal("restored", "task-1", "workspace.list", {"path": "."},
                           required_permissions=("workspace.read",)),
            permissions=("workspace.read",), expected_generation=1,
        )
        self.assertEqual((result.status, result.output), ("completed", {"path": "."}))

        mismatch = DynamicModuleManager(ReadOnlyToolRegistry())
        mismatch.discover(
            DynamicModuleSpec(
                "workspace-module", "2", provides=("workspace.read",),
                tools=(ToolSpec("workspace.list", "1", permissions=("workspace.read",)),),
            ),
            {"workspace.list": lambda arguments: {"path": arguments["path"]}},
        )
        with self.assertRaises(ValueError):
            mismatch.restore_state(payload, permissions=("workspace.read",))

        broken_sequence = json.loads(json.dumps(payload))
        broken_sequence["events"][1]["sequence"] = 99
        with self.assertRaises(ValueError):
            second.restore_state(broken_sequence, permissions=("workspace.read",))

        broken_generation = json.loads(json.dumps(payload))
        broken_generation["events"][-1]["generation"] = 0
        with self.assertRaises(ValueError):
            second.restore_state(broken_generation, permissions=("workspace.read",))

    def test_dynamic_module_event_history_allows_a_valid_hot_replacement(self):
        first_registry = ReadOnlyToolRegistry()
        first = DynamicModuleManager(first_registry)
        first.discover(
            DynamicModuleSpec(
                "reloadable", "1", tools=(ToolSpec("reload.read", "1"),),
            ),
            {"reload.read": lambda arguments: {"version": 1}},
        )
        first.plug("reloadable")
        first.reload(
            "reloadable",
            DynamicModuleSpec("reloadable", "2", tools=(ToolSpec("reload.read", "2"),)),
            {"reload.read": lambda arguments: {"version": 2}},
        )
        payload = json.loads(json.dumps(first.export_state()))

        second = DynamicModuleManager(ReadOnlyToolRegistry())
        second.discover(
            DynamicModuleSpec("reloadable", "2", tools=(ToolSpec("reload.read", "2"),)),
            {"reload.read": lambda arguments: {"version": 2}},
        )
        second.restore_state(payload)
        self.assertEqual(second.info("reloadable").state, "active")

    def test_json_state_store_round_trip_is_atomic_and_detects_tampering(self):
        payload = {"task": "task-1", "values": (1, True, None), "nested": {"key": "value"}}
        with TemporaryDirectory() as directory:
            store = JsonStateStore(directory)
            target = store.save("runtime", payload)
            self.assertTrue(store.exists("runtime"))
            self.assertEqual(store.load("runtime"), {
                "task": "task-1", "values": [1, True, None], "nested": {"key": "value"}
            })
            self.assertEqual(tuple(Path(directory).glob("*.tmp")), ())

            envelope = json.loads(target.read_text(encoding="utf-8"))
            envelope["payload"]["task"] = "tampered"
            target.write_text(json.dumps(envelope), encoding="utf-8")
            with self.assertRaises(ValueError):
                store.load("runtime")

    def test_json_state_store_rejects_unsafe_keys_and_non_json_values(self):
        with TemporaryDirectory() as directory:
            store = JsonStateStore(directory)
            with self.assertRaises(ValueError):
                store.save("../runtime", {})
            with self.assertRaises(TypeError):
                store.save("runtime", {"invalid": object()})

    def test_permission_and_budget_fail_closed(self):
        calls = []
        runtime = AgentRuntime(self.task(budget=0), self.registry(calls), permissions=("workspace.read",))
        runtime.propose(self.proposal())
        result = runtime.execute("action-1")
        self.assertEqual((result.status, result.error, runtime.state.phase),
                         ("blocked", "budget_exhausted", "pause"))
        self.assertFalse(calls)

        denied = AgentRuntime(AgentTask("task-2", "inspect", permissions=(), budget=5),
                              self.registry(calls), permissions=())
        denied.propose(self.proposal(task_id="task-2"))
        result = denied.execute("action-1")
        self.assertEqual((result.status, result.error), ("blocked", "permission_denied"))
        self.assertFalse(calls)

    def test_tool_input_schema_blocks_invalid_arguments_before_the_handler_runs(self):
        calls = []
        registry = ReadOnlyToolRegistry()
        registry.register(
            ToolSpec(
                "workspace.list", "1",
                input_schema={
                    "type": "object",
                    "required": ("path",),
                    "properties": {"path": {"type": "string"}},
                    "additionalProperties": False,
                },
            ),
            lambda arguments: calls.append(arguments) or {"ok": True},
        )
        runtime = AgentRuntime(self.task(), registry, permissions=())
        runtime.propose(ActionProposal("bad-input", "task-1", "workspace.list", {"limit": 1}))
        result = runtime.execute("bad-input")
        self.assertEqual((result.status, result.error), ("blocked", "input_schema_failed"))
        self.assertFalse(calls)

    def test_tool_output_schema_turns_an_invalid_handler_result_into_a_failure(self):
        registry = ReadOnlyToolRegistry()
        registry.register(
            ToolSpec(
                "workspace.list", "1",
                output_schema={
                    "type": "object",
                    "required": ("files",),
                    "properties": {"files": {"type": "array", "items": {"type": "string"}}},
                    "additionalProperties": False,
                },
            ),
            lambda _: {"files": [1]},
        )
        runtime = AgentRuntime(self.task(), registry, permissions=())
        runtime.propose(ActionProposal("bad-output", "task-1", "workspace.list"))
        result = runtime.execute("bad-output")
        self.assertEqual((result.status, result.error, runtime.state.phase),
                         ("failed", "output_schema_failed", "fail"))

    def test_tool_schema_definition_rejects_unknown_keywords(self):
        with self.assertRaises(ValueError):
            ToolSpec("invalid", "1", input_schema={"unknown": True})

    def test_tool_version_is_part_of_the_action_contract(self):
        calls = []
        registry = self.registry(calls)
        runtime = AgentRuntime(self.task(), registry, permissions=("workspace.read",))
        runtime.propose(ActionProposal("versioned", "task-1", "workspace.list", {},
                                       tool_version="2"))
        result = runtime.execute("versioned")
        self.assertEqual((result.status, result.error), ("blocked", "tool_version_mismatch"))
        self.assertFalse(calls)

    def test_unknown_tools_are_rejected_before_execution(self):
        runtime = AgentRuntime(self.task(), ReadOnlyToolRegistry(), permissions=("workspace.read",))
        with self.assertRaises(ValueError):
            runtime.propose(ActionProposal("unknown", "task-1", "missing"))

    def test_handler_failure_is_recorded_without_exposing_exception_details(self):
        registry = ReadOnlyToolRegistry()
        registry.register(ToolSpec("broken", "1"), lambda _: 1 / 0)
        runtime = AgentRuntime(self.task(), registry, permissions=())
        runtime.propose(ActionProposal("broken-action", "task-1", "broken"))
        result = runtime.execute("broken-action")
        self.assertEqual((result.status, result.error, runtime.state.phase),
                         ("failed", "tool_execution_failed", "fail"))

    def test_side_effecting_tools_are_not_allowed_in_the_first_registry(self):
        with self.assertRaises(ValueError):
            ReadOnlyToolRegistry().register(ToolSpec("write", "1", side_effects=True), lambda _: None)

    def test_dsh_module_is_auto_plugged_on_demand_and_unplug_invalidates_pending_work(self):
        registry = ReadOnlyToolRegistry()
        cleanups = []
        manager = DynamicModuleManager(registry)
        manager.discover(
            DynamicModuleSpec(
                "workspace-module", "1", provides=("workspace.read",),
                tools=(ToolSpec("workspace.list", "1", permissions=("workspace.read",)),),
            ),
            {"workspace.list": lambda arguments: {"path": arguments["path"]}},
            cleanup=lambda: cleanups.append("workspace-module"),
        )
        runtime = AgentRuntime(self.task(), registry, permissions=("workspace.read",), modules=manager)
        runtime.propose(self.proposal())
        self.assertEqual(manager.info("workspace-module").state, "active")
        manager.unplug("workspace-module")
        result = runtime.execute("action-1")
        self.assertEqual((result.status, result.error), ("blocked", "capability_unavailable"))
        self.assertEqual(cleanups, ["workspace-module"])
        self.assertTrue(any(event.kind == "module_module_active" for event in runtime.state.events))

    def test_module_approval_blocks_auto_plug_until_explicitly_granted(self):
        registry = ReadOnlyToolRegistry()
        manager = DynamicModuleManager(registry, require_approval=True)
        manager.discover(
            DynamicModuleSpec(
                "workspace-module", "1", provides=("workspace.read",),
                tools=(ToolSpec("workspace.list", "1", permissions=("workspace.read",)),),
            ),
            {"workspace.list": lambda arguments: {"path": arguments["path"]}},
        )
        with self.assertRaises(RuntimeError):
            manager.ensure_tool("workspace.list", permissions=("workspace.read",))
        self.assertEqual(manager.info("workspace-module").state, "pending")
        self.assertEqual(manager.info("workspace-module").reason, "approval_required")
        manager.approve("workspace-module", reason="human_review", actor="alice",
                        credential="approval-token")
        self.assertEqual(manager.info("workspace-module").state, "active")
        self.assertTrue(manager.info("workspace-module").approved)
        self.assertEqual(manager.info("workspace-module").approval_reason, "human_review")
        self.assertEqual(manager.info("workspace-module").approval_actor, "alice")
        self.assertEqual(manager.info("workspace-module").approval_credential_digest,
                         hashlib.sha256(b"approval-token").hexdigest())
        active_payload = json.loads(json.dumps(manager.export_state()))
        self.assertEqual(active_payload["modules"][0]["approval"], {
            "approved": True,
            "reason": "human_review",
            "actor": "alice",
            "credential_digest": hashlib.sha256(b"approval-token").hexdigest(),
            "source": "local",
            "cost": 1,
            "risk": "low",
        })
        manager.revoke_approval("workspace-module", actor="bob", credential="revoke-token")
        self.assertEqual(manager.info("workspace-module").state, "quarantined")
        self.assertFalse(manager.info("workspace-module").approved)
        self.assertEqual(manager.info("workspace-module").approval_reason, "approval_revoked")
        self.assertEqual(manager.info("workspace-module").approval_actor, "bob")

        restored = DynamicModuleManager(ReadOnlyToolRegistry(), require_approval=True)
        restored.discover(
            DynamicModuleSpec(
                "workspace-module", "1", provides=("workspace.read",),
                tools=(ToolSpec("workspace.list", "1", permissions=("workspace.read",)),),
            ),
            {"workspace.list": lambda arguments: {"path": arguments["path"]}},
        )
        with self.assertRaises(PermissionError):
            restored.restore_state(active_payload, permissions=("workspace.read",))
        self.assertEqual(restored.info("workspace-module").state, "discovered")

        tampered = json.loads(json.dumps(active_payload))
        tampered["modules"][0]["approval"]["cost"] = 7
        plain = DynamicModuleManager(ReadOnlyToolRegistry())
        plain.discover(
            DynamicModuleSpec(
                "workspace-module", "1", provides=("workspace.read",),
                tools=(ToolSpec("workspace.list", "1", permissions=("workspace.read",)),),
            ),
            {"workspace.list": lambda arguments: {"path": arguments["path"]}},
        )
        with self.assertRaises(ValueError):
            plain.restore_state(tampered, permissions=("workspace.read",))

        legacy = json.loads(json.dumps(active_payload))
        legacy["modules"][0]["approval"].pop("actor")
        legacy["modules"][0]["approval"].pop("credential_digest")
        legacy_manager = DynamicModuleManager(ReadOnlyToolRegistry())
        legacy_manager.discover(
            DynamicModuleSpec(
                "workspace-module", "1", provides=("workspace.read",),
                tools=(ToolSpec("workspace.list", "1", permissions=("workspace.read",)),),
            ),
            {"workspace.list": lambda arguments: {"path": arguments["path"]}},
        )
        legacy_manager.restore_state(legacy, permissions=("workspace.read",))
        self.assertEqual(legacy_manager.info("workspace-module").state, "active")
        with self.assertRaises(ValueError):
            manager.approve("workspace-module", credential=" ")

    def test_module_source_cost_and_risk_policy_requires_review_for_selected_modules(self):
        registry = ReadOnlyToolRegistry()

        def needs_review(spec):
            return (spec.source != "local" or spec.cost > 2
                    or spec.risk in ("high", "critical"))

        manager = DynamicModuleManager(registry, approval_policy=needs_review)
        manager.discover(
            DynamicModuleSpec(
                "local-module", "1", tools=(ToolSpec("local.read", "1"),),
                source="local", cost=1, risk="low",
            ),
            {"local.read": lambda _: "local"},
        )
        manager.discover(
            DynamicModuleSpec(
                "external-module", "1", tools=(ToolSpec("external.read", "1"),),
                source="external", cost=5, risk="high",
            ),
            {"external.read": lambda _: "external"},
        )
        manager.ensure_tool("local.read")
        self.assertEqual(manager.info("local-module").state, "active")
        with self.assertRaises(RuntimeError):
            manager.ensure_tool("external.read")
        self.assertEqual(manager.info("external-module").reason, "approval_required")
        manager.approve("external-module", reason="source reviewed")
        self.assertEqual(manager.info("external-module").state, "active")
        with self.assertRaises(ValueError):
            DynamicModuleSpec("invalid-risk", "1", risk="unknown")

    def test_external_approval_authorizer_must_accept_actor_and_credential(self):
        registry = ReadOnlyToolRegistry()
        decisions = []

        def authorize(spec, actor, credential):
            decisions.append((spec.module_id, actor, credential))
            return actor == "alice" and credential == "approval-token"

        manager = DynamicModuleManager(registry, approval_authorizer=authorize)
        manager.discover(
            DynamicModuleSpec("authorized-module", "1",
                              tools=(ToolSpec("authorized.read", "1"),)),
            {"authorized.read": lambda _: "ok"},
        )
        with self.assertRaises(RuntimeError):
            manager.ensure_tool("authorized.read")
        with self.assertRaises(PermissionError):
            manager.approve("authorized-module", actor="mallory", credential="approval-token")
        self.assertEqual(manager.info("authorized-module").reason,
                         "approval_authorization_denied")
        manager.approve("authorized-module", actor="alice", credential="approval-token")
        self.assertEqual(manager.info("authorized-module").state, "active")
        self.assertEqual(decisions, [
            ("authorized-module", "mallory", "approval-token"),
            ("authorized-module", "alice", "approval-token"),
        ])

        audit_manager = DynamicModuleManager(approval_authorizer=authorize)
        audit_manager.discover(
            DynamicModuleSpec("audit-module", "1"),
        )
        audit_manager.approve("audit-module", actor="alice", credential="approval-token")
        audit_payload = json.loads(json.dumps(audit_manager.export_state()))
        restored = DynamicModuleManager(approval_authorizer=authorize)
        restored.discover(DynamicModuleSpec("audit-module", "1"))
        restored.restore_state(audit_payload)
        self.assertFalse(restored.info("audit-module").approved)

    def test_async_disposer_is_awaited_before_contributions_are_removed(self):
        registry = ReadOnlyToolRegistry()
        manager = DynamicModuleManager(registry)
        observed = []

        async def cleanup():
            observed.append((manager.info("async-module").state,
                             registry.owner("async.read")))
            await asyncio.sleep(0)
            observed.append((manager.info("async-module").state,
                             registry.owner("async.read")))

        manager.discover(
            DynamicModuleSpec("async-module", "1", tools=(ToolSpec("async.read", "1"),)),
            {"async.read": lambda _: "ok"},
            cleanup=cleanup,
        )
        manager.plug("async-module")
        info = asyncio.run(manager.unplug_async("async-module"))
        self.assertEqual(observed, [("unloading", "async-module"),
                                    ("unloading", "async-module")])
        self.assertEqual(info.state, "unplugged")
        with self.assertRaises(KeyError):
            registry.spec("async.read")

    def test_sync_unplug_adapts_an_async_disposer_when_no_event_loop_is_running(self):
        registry = ReadOnlyToolRegistry()
        manager = DynamicModuleManager(registry)
        completed = []

        async def cleanup():
            await asyncio.sleep(0)
            completed.append("done")

        manager.discover(
            DynamicModuleSpec("sync-adapter", "1", tools=(ToolSpec("sync.read", "1"),)),
            {"sync.read": lambda _: "ok"},
            cleanup=cleanup,
        )
        manager.plug("sync-adapter")
        manager.unplug("sync-adapter")
        self.assertEqual(completed, ["done"])
        self.assertEqual(manager.info("sync-adapter").reason, None)

    def test_dependency_unload_suspends_dependents_and_replug_wakes_them(self):
        registry = ReadOnlyToolRegistry()
        manager = DynamicModuleManager(registry)
        manager.discover(DynamicModuleSpec("provider", "1", provides=("provider",)))
        manager.discover(
            DynamicModuleSpec(
                "consumer", "1", requires=("provider",),
                tools=(ToolSpec("consumer.read", "1"),),
            ),
            {"consumer.read": lambda _: "ok"},
        )
        manager.plug("consumer")
        self.assertEqual((manager.info("provider").state, manager.info("consumer").state),
                         ("active", "active"))
        manager.unplug("provider")
        self.assertEqual((manager.info("provider").state, manager.info("consumer").state),
                         ("unplugged", "pending"))
        manager.plug("provider")
        self.assertEqual(manager.info("consumer").state, "active")

    def test_module_axis_contributions_are_owned_and_removed_with_the_module(self):
        catalog = DynamicAxisCatalog()
        manager = DynamicModuleManager(axis_catalog=catalog)
        manager.discover(
            DynamicModuleSpec("time-axis", "1", provides=("time",),
                              axes=(Axis("time.when", "when did it happen", fields=("time",)),)),
        )
        manager.ensure_capability("time")
        self.assertEqual(catalog.axis("time.when").question, "when did it happen")
        self.assertEqual(manager.snapshot().axes, ("time.when",))
        manager.sleep("time-axis")
        with self.assertRaises(KeyError):
            catalog.axis("time.when")

    def test_active_axis_modules_compile_to_an_immutable_versioned_lantern_domain(self):
        catalog = DynamicAxisCatalog()
        manager = DynamicModuleManager(axis_catalog=catalog)
        manager.discover(
            DynamicModuleSpec(
                "space-axis", "1",
                axes=(Axis("space.where", "where is it", fields=("space",)),),
            ),
        )
        manager.plug("space-axis")
        domain = manager.compile_lantern(version="knowledge")
        self.assertEqual(tuple(domain.axes), ("space.where",))
        self.assertEqual(domain.version, "knowledge@modules-1.axes-1")
        manager.sleep("space-axis")
        self.assertEqual(tuple(domain.axes), ("space.where",))
        with self.assertRaises(ValueError):
            manager.compile_lantern(version="knowledge")

    def test_quality_gate_excludes_quarantined_axes_from_dynamic_domain(self):
        catalog = DynamicAxisCatalog()
        manager = DynamicModuleManager(axis_catalog=catalog)
        manager.discover(
            DynamicModuleSpec(
                "space-axis", "1",
                axes=(
                    Axis("space.where", "where is it", fields=("space",)),
                    Axis("space.when", "when is it", fields=("time",)),
                ),
            ),
        )
        manager.plug("space-axis")
        specs = catalog.describe_specs()
        quality = (AxisQualityStore().register(specs[0]).register(specs[1])
                   .set_status("space.when", "quarantined"))
        domain = manager.compile_lantern(version="knowledge", quality_store=quality)
        self.assertEqual(tuple(domain.axes), ("space.where",))
        with self.assertRaises(ValueError):
            manager.compile_lantern(version="knowledge", axes=("space.when",),
                                    quality_store=quality)

    def test_dynamic_modules_contribute_rules_to_the_immutable_domain_snapshot(self):
        basis = Principle("unit", "test convention", "check a derivation",
                          "same subject", "accepted result", "rejected result", "test_agent.py")
        rule = Rule(
            "time.day", ("time.when",), "time.day", "derive the day", basis,
            lambda values: values["time.when"] + "!",
            lambda values, candidate: candidate == values["time.when"] + "!",
        )
        axes = DynamicAxisCatalog()
        rules = DynamicRuleCatalog()
        manager = DynamicModuleManager(axis_catalog=axes, rule_catalog=rules)
        manager.discover(
            DynamicModuleSpec(
                "time-knowledge", "1", provides=("time",),
                axes=(Axis("time.when", "when did it happen", fields=("time",)),),
                rules=(rule,),
            ),
        )
        manager.plug("time-knowledge")
        snapshot = manager.snapshot()
        self.assertEqual((snapshot.rules, snapshot.rule_generation), (("time.day",), 1))
        domain = manager.compile_lantern(version="knowledge")
        result = domain.run(Task("subject", ("time.day",)), {"time.when": "today"})
        self.assertEqual((result.status, result.answers["time.day"]), ("resolved", "today!"))
        self.assertEqual(domain.version, "knowledge@modules-1.axes-1.rules-1")
        manager.sleep("time-knowledge")
        with self.assertRaises(KeyError):
            rules.rule("time.day")
        self.assertEqual(domain.run(Task("subject", ("time.day",)),
                                    {"time.when": "today"}).answers["time.day"], "today!")

    def test_project_wakes_capabilities_compiles_axes_and_records_the_projection(self):
        catalog = DynamicAxisCatalog()
        manager = DynamicModuleManager(axis_catalog=catalog)
        manager.discover(
            DynamicModuleSpec(
                "time-axis", "1", provides=("time",),
                axes=(Axis("time.when", "when did it happen", fields=("time",)),),
            ),
        )
        runtime = AgentRuntime(self.task(), ReadOnlyToolRegistry(),
                               permissions=("workspace.read",), modules=manager)
        result = runtime.project(
            Task("subject", ("time.when",)),
            axis_keys=("time.when",),
            facts={"time.when": "today"},
            version="knowledge",
        )
        self.assertEqual((result.status, result.answers["time.when"]), ("resolved", "today"))
        self.assertEqual(runtime.state.phase, "verify")
        event = runtime.state.events[-1]
        self.assertEqual((event.kind, event.payload["domain_version"]),
                         ("projection_completed", "knowledge@modules-1.axes-1"))
        self.assertFalse(event.payload["stale"])
        record_fields = {field: event.payload[field] for field in ProjectionRecord.__dataclass_fields__}
        record = ProjectionRecord(**record_fields)
        self.assertRegex(record.projection_id, r"^projection-[0-9a-f]{64}$")
        self.assertEqual(event.payload["provenance"]["identity"]["task_id"], "task-1")
        self.assertEqual((record.status, record.spent), ("resolved", result.spent))
        self.assertEqual(record.result_digest, runtime._result_digest(result))
        self.assertEqual(record.cycles[0]["observed_axes"], ("time.when",))
        self.assertNotIn("quote", json.dumps(event.to_dict(), ensure_ascii=False))
        exported = json.loads(json.dumps(runtime.export_state()))
        del exported["events"][-1]["payload"]["result_digest"]
        with self.assertRaises(ValueError):
            runtime.restore_state(exported)

    def test_projection_pauses_when_a_module_changes_during_the_projection(self):
        catalog = DynamicAxisCatalog()
        manager = DynamicModuleManager(axis_catalog=catalog)
        manager.discover(
            DynamicModuleSpec(
                "time-axis", "1", provides=("time",),
                axes=(Axis("time.when", "when did it happen", fields=("time",)),),
            ),
        )
        runtime = AgentRuntime(self.task(), ReadOnlyToolRegistry(),
                               permissions=("workspace.read",), modules=manager)

        def reader(task, axis):
            manager.sleep("time-axis")
            return Observation("known", "today", task.subject)

        result = runtime.project(Task("subject", ("time.when",)), capabilities=("time",),
                                 reader=reader, version="knowledge")
        self.assertEqual(result.answers["time.when"], "today")
        self.assertEqual(runtime.state.phase, "pause")
        self.assertTrue(runtime.state.events[-1].payload["stale"])

    def test_module_reload_restores_the_previous_version_after_activation_failure(self):
        registry = ReadOnlyToolRegistry()
        manager = DynamicModuleManager(registry)
        manager.discover(
            DynamicModuleSpec("reloadable", "1", tools=(ToolSpec("reload.read", "1"),)),
            {"reload.read": lambda _: "old"},
        )
        manager.plug("reloadable")
        registry.register(ToolSpec("occupied", "1"), lambda _: "occupied")
        with self.assertRaises(RuntimeError):
            manager.reload(
                "reloadable",
                DynamicModuleSpec("reloadable", "2", tools=(ToolSpec("occupied", "2"),)),
                {"occupied": lambda _: "new"},
            )
        self.assertEqual(manager.info("reloadable").state, "active")
        self.assertEqual(manager.info("reloadable").spec.version, "1")
        proposal = ActionProposal("reload-check", "task-1", "reload.read")
        self.assertEqual(registry.execute(proposal).output, "old")

    def test_cleanup_failure_is_recorded_after_contributions_are_removed(self):
        registry = ReadOnlyToolRegistry()
        manager = DynamicModuleManager(registry)
        manager.discover(
            DynamicModuleSpec("unstable", "1", tools=(ToolSpec("unstable.read", "1"),)),
            {"unstable.read": lambda _: "ok"},
            cleanup=lambda: (_ for _ in ()).throw(RuntimeError("cleanup")),
        )
        manager.plug("unstable")
        manager.unplug("unstable")
        self.assertEqual(manager.info("unstable").state, "unplugged")
        self.assertEqual(manager.info("unstable").reason, "cleanup_failed")
        with self.assertRaises(KeyError):
            registry.spec("unstable.read")
        self.assertTrue(any(event.kind == "module_cleanup_failed" for event in manager.events))

    def test_contracts_reject_bad_values(self):
        with self.assertRaises(ValueError):
            AgentTask("task", "goal", budget=-1)
        with self.assertRaises(ValueError):
            ToolSpec("tool", "1", cost=0)
        with self.assertRaises(ValueError):
            ActionResult("a", "unknown")
        with self.assertRaises(TypeError):
            AgentRuntime(self.task(), object())

    def test_agent_facade_keeps_the_split_runtime_layers_compatible(self):
        from lantern.framework.agent import AgentRuntime as FacadeRuntime
        from lantern.framework.agents.dynamic_modules import DynamicRuleCatalog as LayerRuleCatalog
        from lantern.framework.agents.runtime import AgentRuntime as LayerRuntime

        self.assertIs(AgentRuntime, FacadeRuntime)
        self.assertIs(AgentRuntime, LayerRuntime)
        self.assertIs(DynamicRuleCatalog, LayerRuleCatalog)


if __name__ == "__main__":
    unittest.main()
