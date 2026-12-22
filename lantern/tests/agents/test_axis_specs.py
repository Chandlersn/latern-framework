"""Axis metadata, identity and dynamic catalog registration."""

import unittest

from lantern import (Axis, AxisSpec, DynamicAxisCatalog, DynamicModuleManager,
                DynamicModuleSpec)


class AxisSpecTests(unittest.TestCase):
    def spec(self, key="money.origin"):
        return AxisSpec(
            Axis(key, "money was created under which arrangement", fields=("money",)),
            version="v2",
            domains=("economics",),
            angles=("causal", "historical"),
            applicability=("currency",),
            evidence_policy="source_required",
        )

    def test_axis_spec_has_structured_metadata_and_stable_fingerprint(self):
        spec = self.spec()
        rebuilt = AxisSpec.from_dict(spec.to_dict())
        self.assertEqual((spec.key, spec.domains, spec.angles, spec.applicability),
                         ("money.origin", ("economics",), ("causal", "historical"),
                          ("currency",)))
        self.assertEqual(spec.fingerprint, rebuilt.fingerprint)
        with self.assertRaises(ValueError):
            AxisSpec(spec.axis, evidence_policy="unknown")

    def test_catalog_keeps_specs_and_legacy_axes_get_a_default_spec(self):
        catalog = DynamicAxisCatalog()
        spec = self.spec()
        catalog.register_spec(spec, owner="economics-module")
        catalog.register(Axis("money.carrier", "what carries money"))
        self.assertEqual(catalog.spec("money.origin"), spec)
        self.assertEqual(catalog.axis_fingerprint("money.origin"), spec.fingerprint)
        self.assertEqual(catalog.spec("money.carrier").key, "money.carrier")
        self.assertEqual(tuple(item.key for item in catalog.describe_specs()),
                         ("money.carrier", "money.origin"))

    def test_dynamic_module_registers_axis_specs_with_its_axes(self):
        catalog = DynamicAxisCatalog()
        manager = DynamicModuleManager(axis_catalog=catalog)
        axis_spec = self.spec("time.when")
        manager.discover(DynamicModuleSpec(
            "time-module", "1", provides=("time",),
            axes=(axis_spec.axis,), axis_specs=(axis_spec,),
        ))
        manager.ensure_capability("time")
        self.assertEqual(catalog.spec("time.when"), axis_spec)
        self.assertEqual(catalog.spec("time.when").fingerprint, axis_spec.fingerprint)


if __name__ == "__main__":
    unittest.main()
