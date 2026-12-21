"""Validated candidates activate into replayable domain versions."""

from dataclasses import replace
import unittest

from .. import (Axis, ActivationRecord, Lantern, OperationActivationManager,
                PartitionIdentity, Principle, Rule)
from ..framework import Field, OperationCandidate


def principle():
    return Principle("shape", "morphometry", "a", "b", "c", "d", "doi:shape")


def candidate(status="validated"):
    parts = (PartitionIdentity("A", "1", "fit"), PartitionIdentity("B", "1", "val"))
    return OperationCandidate("shape_ratio", "ratio",
                              (("longitudinal", "mm"), ("transverse", "mm")),
                              ("candidate_ratio", "coefficient"), "part", "part",
                              principle(), "grounded", "A", parts, status=status)


def factory(c):
    return Rule(c.key, ("a", "b"), c.output[0], "q?", principle(),
                lambda v: 1, lambda v, y: True,
                field=Field(c.output[1], c.output[0], "part"))


def base():
    return Lantern((Axis("a", "qa"), Axis("b", "qb")), version="v0")


class OperationActivationTests(unittest.TestCase):
    def test_unvalidated_candidate_is_rejected(self):
        manager = OperationActivationManager(base())
        for status in ("proposed", "dormant", "rejected"):
            with self.subTest(status=status), self.assertRaises(ValueError):
                manager.activate(candidate(status), factory, version="v" + status)

    def test_activation_creates_new_version_and_keeps_base(self):
        manager = OperationActivationManager(base())
        v1 = manager.activate(candidate(), factory, version="v1", owner="coder")
        self.assertEqual(v1.version, "v1")
        self.assertIn("shape_ratio", v1.rules)
        self.assertNotIn("shape_ratio", manager.resolve("v0").rules)
        self.assertEqual(manager.status_of("v1"), "active")

    def test_rule_factory_must_preserve_principle(self):
        manager = OperationActivationManager(base())
        wrong = Principle("other", "d", "a", "b", "c", "d", "src")
        def bad_factory(c):
            return Rule(c.key, ("a", "b"), c.output[0], "q?", wrong,
                        lambda v: 1, lambda v, y: True)
        with self.assertRaises(ValueError):
            manager.activate(candidate(), bad_factory, version="vbad")

    def test_withdrawal_keeps_replay_and_refusal_history(self):
        manager = OperationActivationManager(base())
        manager.activate(candidate(), factory, version="v1")
        record = manager.withdraw("v1", reason="source_retracted")
        self.assertEqual((record.status, record.parent), ("withdrawn", "v0"))
        self.assertEqual(manager.status_of("v1"), "withdrawn")
        self.assertEqual(manager.resolve("v1").version, "v1")
        self.assertIn("shape_ratio", manager.resolve("v1").rules)
        self.assertEqual(manager.candidate("v1").principle.key, "shape")

    def test_generation_monotonic_and_export_callback_free(self):
        manager = OperationActivationManager(base())
        manager.activate(candidate(), factory, version="v1")
        manager.withdraw("v1", reason="r")
        records = manager.describe()
        self.assertEqual([r["generation"] for r in records], [1, 2])
        self.assertNotIn("derive", str(records))
        self.assertNotIn("verify", str(records))

    def test_duplicate_version_and_non_factory_rejected(self):
        manager = OperationActivationManager(base())
        manager.activate(candidate(), factory, version="v1")
        with self.assertRaises(ValueError):
            manager.activate(candidate(), factory, version="v1")
        with self.assertRaises(TypeError):
            manager.activate(candidate(), "not callable", version="v2")

    def test_activation_record_contract(self):
        with self.assertRaises(ValueError):
            ActivationRecord("v", None, "fp", "unknown", 1)
        self.assertTrue(replace(candidate(), status="validated").status == "validated")


if __name__ == "__main__":
    unittest.main()
