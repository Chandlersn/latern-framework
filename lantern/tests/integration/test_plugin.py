"""Host-neutral ProjectionPlugin contract tests."""

import unittest
from tempfile import TemporaryDirectory

from lantern.core import Axis
from lantern.framework import (AxisQualityStore, AxisSpec, DynamicAxisCatalog, DynamicModuleManager,
                         DynamicModuleSpec, PluginManifest, ProjectionPlugin,
                         ProjectionRequest, ProjectionResponse, JsonStateStore,
                         Principle, ReadOnlyToolRegistry, Rule)


class ProjectionPluginTests(unittest.TestCase):
    def test_local_projection_returns_manifest_result_and_replay_bundle(self):
        request = ProjectionRequest(
            subject="plugin-demo",
            goals=("amount",),
            axes=(Axis("amount", "what is the amount"),),
            facts={"amount": 3},
            documents={"private": "source material"},
        )
        plugin = ProjectionPlugin()
        response = plugin.project(request)

        self.assertIsInstance(response, ProjectionResponse)
        self.assertEqual(response.status, "resolved")
        self.assertEqual(response.result.answers, {"amount": 3})
        self.assertEqual(response.manifest.plugin_id, "lantern.projection")
        self.assertIsNotNone(response.projection_id)
        self.assertEqual(response.claims[0]["status"], "verified")
        self.assertEqual(response.evidence[0]["value"], 3)
        self.assertIn("agent", response.bundle)
        self.assertNotIn("documents", request.to_dict())
        self.assertNotIn("facts", request.to_dict())

        with TemporaryDirectory() as state_dir:
            store = JsonStateStore(state_dir)
            target = plugin.save_bundle(response, store, "plugin-demo")
            self.assertTrue(target.is_file())
            self.assertEqual(store.load("plugin-demo"), response.to_dict()["bundle"])

    def test_callable_model_provider_is_bound_to_document_adapters(self):
        calls = []

        def model(payload):
            calls.append(payload["operation"])
            if payload["operation"] == "observe":
                return {
                    "axis": "status",
                    "status": "known",
                    "source": "source",
                    "quote": "status=ready",
                    "value": "ready",
                }
            return {"proposals": []}

        request = ProjectionRequest(
            subject="model-demo",
            goals=("status",),
            axes=(Axis("status", "what is the status"),),
            documents={"source": "status=ready"},
        )
        response = ProjectionPlugin().project(request, model=model)

        self.assertEqual(response.status, "resolved")
        self.assertEqual(response.result.answers, {"status": "ready"})
        self.assertEqual(calls, ["observe"])
        evidence = response.bundle["agent"]["evidence"]
        self.assertEqual(evidence[0]["source"], "source")

    def test_host_model_can_be_bound_once_and_reused_by_future_projections(self):
        def model(payload):
            return {
                "axis": "status",
                "status": "known",
                "source": "source",
                "quote": "status=ready",
                "value": "ready",
            }

        plugin = ProjectionPlugin(model_provider=model)
        request = ProjectionRequest(
            subject="bound-model-demo", goals=("status",),
            axes=(Axis("status", "what is the status"),),
            documents={"source": "status=ready"},
        )

        response = plugin.project(request)

        self.assertEqual(response.result.answers, {"status": "ready"})

    def test_python_request_can_carry_rules_and_run_the_model_proposal_path(self):
        principle = Principle(
            "copy", "test", "status is copied", "status is known",
            "result equals status", "result differs from status", "test/plugin.py",
        )
        rule = Rule(
            "copy-status", ("status",), "result", "copy the status", principle,
            lambda values: values["status"],
            lambda values, result: result == values["status"],
        )
        calls = []

        def model(payload):
            calls.append(payload["operation"])
            if payload["operation"] == "observe":
                return {"axis": "status", "status": "known", "source": "source",
                        "quote": "status=ready", "value": "ready"}
            return {"proposals": [{
                "rule": "copy-status", "question": "copy the status",
                "prediction": "result equals status", "refutation": "result differs from status",
            }]}

        request = ProjectionRequest(
            subject="rule-demo", goals=("result",),
            axes=(Axis("status", "what is the status"),), rules=(rule,),
            documents={"source": "status=ready"},
        )
        response = ProjectionPlugin().project(request, model=model)

        self.assertEqual(response.status, "resolved")
        self.assertEqual(response.result.answers, {"result": "ready"})
        self.assertEqual(calls, ["observe", "propose"])

    def test_custom_manifest_is_exposed_without_changing_the_core_contract(self):
        manifest = PluginManifest(
            plugin_id="host.lantern",
            version="2",
            capabilities=("projection",),
            metadata={"host": "test"},
        )
        plugin = ProjectionPlugin(manifest=manifest)
        self.assertEqual(plugin.describe()["plugin_id"], "host.lantern")
        self.assertEqual(plugin.describe()["metadata"], {"host": "test"})

    def test_dsh_module_manager_can_auto_plug_the_axes_used_by_a_request(self):
        registry = ReadOnlyToolRegistry()
        catalog = DynamicAxisCatalog()
        manager = DynamicModuleManager(registry, axis_catalog=catalog)
        axis = Axis("status", "what is the status")
        manager.discover(DynamicModuleSpec(
            "status-lens", "1", provides=("status-lens",), axes=(axis,),
            axis_specs=(AxisSpec(axis),),
        ))
        request = ProjectionRequest(
            subject="dynamic-demo", goals=("status",),
            capabilities=("status-lens",), facts={"status": "ready"},
        )

        response = ProjectionPlugin(modules=manager, registry=registry).project(request)

        self.assertEqual(response.status, "resolved")
        self.assertEqual(response.result.answers, {"status": "ready"})
        self.assertEqual(manager.info("status-lens").state, "active")
        self.assertEqual(response.bundle["modules"]["modules"][0]["state"], "active")

    def test_quality_store_filters_explicit_axes_before_projection(self):
        good = Axis("status", "what is the status")
        blocked = Axis("internal", "what is the internal state")
        quality = (AxisQualityStore().register(AxisSpec(good)).register(AxisSpec(blocked))
                   .set_status(blocked.key, "quarantined"))
        request = ProjectionRequest(
            subject="quality-gated-demo",
            goals=("status",),
            axes=(good, blocked),
            facts={"status": "ready"},
            quality_store=quality,
            include_unrated=False,
        )
        response = ProjectionPlugin().project(request)
        self.assertEqual(response.status, "resolved")
        self.assertEqual(response.result.answers, {"status": "ready"})

    def test_quality_store_rejects_explicit_axis_metadata_with_wrong_fingerprint(self):
        with self.assertRaises(ValueError):
            ProjectionRequest("test", ("x",), axes=(Axis("x", "original?"),),
                              axis_specs=(AxisSpec(Axis("x", "changed?")),))
        axis = Axis("status", "what is the status")
        quality = AxisQualityStore().register(AxisSpec(axis, domains=("release",)))
        request = ProjectionRequest(
            subject="quality-fingerprint-demo", goals=("status",), axes=(axis,),
            facts={"status": "ready"}, quality_store=quality,
        )
        with self.assertRaises(ValueError):
            ProjectionPlugin().project(request)


if __name__ == "__main__":
    unittest.main()
