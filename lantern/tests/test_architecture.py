"""Architecture manifest and layer boundary tests."""

import json
import unittest

from lantern.architecture import LAYERS, architecture_manifest, layers_for


class ArchitectureTests(unittest.TestCase):
    def test_manifest_is_json_compatible_and_has_unique_layer_keys(self):
        manifest = architecture_manifest()
        json.dumps(manifest, ensure_ascii=False)
        keys = [layer.key for layer in LAYERS]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(manifest["version"], "1")

    def test_runtime_modules_have_one_canonical_layer(self):
        self.assertEqual(layers_for("lantern.framework.engine"), ("kernel",))
        self.assertEqual(layers_for("lantern.framework.plugin"), ("plugin",))
        self.assertEqual(layers_for("lantern.framework.knowledge.planning"), ("knowledge",))
        self.assertEqual(layers_for("lantern.cli"), ("host",))
        self.assertEqual(layers_for("lantern.example_study"), ("research",))
        self.assertEqual(layers_for("lantern.framework.operation_catalog"), ("reasoning",))
        self.assertEqual(layers_for("lantern.framework.operation_activation"), ("lifecycle",))

    def test_unknown_modules_are_not_silently_assigned(self):
        self.assertEqual(layers_for("third_party.agent"), ())
        with self.assertRaises(ValueError):
            layers_for("")


if __name__ == "__main__":
    unittest.main()
