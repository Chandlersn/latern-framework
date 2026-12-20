"""Host-neutral ProjectionPlugin contract tests."""

import unittest

from ..core import Axis
from ..framework import (AxisSpec, DynamicAxisCatalog, DynamicModuleManager,
                         DynamicModuleSpec, PluginManifest, ProjectionPlugin,
                         ProjectionRequest, ProjectionResponse, ReadOnlyToolRegistry)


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
        self.assertIn("agent", response.bundle)
        self.assertNotIn("documents", request.to_dict())
        self.assertNotIn("facts", request.to_dict())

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


if __name__ == "__main__":
    unittest.main()
