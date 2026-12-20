"""The first runtime contracts are read-only, replayable and fail closed."""

import json
import unittest

from . import (ActionProposal, ActionResult, AgentRuntime, AgentTask, Axis, DynamicAxisCatalog,
               DynamicModuleManager, DynamicModuleSpec, ReadOnlyToolRegistry, ToolSpec)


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


if __name__ == "__main__":
    unittest.main()
