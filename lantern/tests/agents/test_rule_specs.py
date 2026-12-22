"""Rule provenance metadata and dynamic catalog registration."""

import json
import unittest

from lantern import (DynamicModuleManager, DynamicModuleSpec, DynamicRuleCatalog,
                RuleSpec)
from lantern.tests.support import rule


class RuleSpecTests(unittest.TestCase):
    def spec(self, item=None):
        item = item or rule("total", "amount", key="sum.amount")
        return item, RuleSpec.from_rule(
            item, version="v2", source="accounting-standard",
            domains=("economics",), applicability=("currency",),
        )

    def test_rule_spec_is_safe_metadata_with_stable_fingerprint(self):
        item, spec = self.spec()
        restored = RuleSpec(**json.loads(json.dumps(spec.to_dict())))
        self.assertTrue(spec.matches(item))
        self.assertEqual((spec.key, spec.source, spec.inputs, spec.principle),
                         ("sum.amount", "accounting-standard", ("amount",),
                          item.principle.key))
        self.assertEqual(spec.fingerprint, restored.fingerprint)
        self.assertNotIn("derive", json.dumps(spec.to_dict()))

    def test_rule_catalog_keeps_specs_and_rejects_mismatched_metadata(self):
        item, spec = self.spec()
        catalog = DynamicRuleCatalog()
        catalog.register_spec(item, spec, owner="accounting-module")
        self.assertEqual(catalog.spec(item.key), spec)
        self.assertEqual(catalog.rule_fingerprint(item.key), spec.fingerprint)
        with self.assertRaises(ValueError):
            catalog.register(rule("other", "amount", key=item.key), owner="other")

    def test_dynamic_module_registers_rule_specs_with_its_rules(self):
        item, spec = self.spec()
        catalog = DynamicRuleCatalog()
        manager = DynamicModuleManager(rule_catalog=catalog)
        manager.discover(DynamicModuleSpec(
            "accounting-module", "1", provides=("accounting",),
            rules=(item,), rule_specs=(spec,),
        ))
        manager.ensure_capability("accounting")
        self.assertEqual(catalog.spec(item.key), spec)


if __name__ == "__main__":
    unittest.main()
