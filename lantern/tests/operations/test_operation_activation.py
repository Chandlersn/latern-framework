"""Validated candidates activate into replayable domain versions."""

from dataclasses import replace
import json
import unittest

from lantern import (Axis, ActivationRecord, Lantern, OperationActivationManager,
                PartitionIdentity, Principle, Rule)
from lantern.framework import Field, OperationCandidate


def principle():
    return Principle("shape", "morphometry", "a", "b", "c", "d", "doi:shape")


def candidate(status="validated"):
    parts = (PartitionIdentity("A", "1", "fit"), PartitionIdentity("B", "1", "val"))
    return OperationCandidate("shape_ratio", "ratio",
                              (("longitudinal", "mm"), ("transverse", "mm")),
                              ("candidate_ratio", "coefficient"), "part", "part",
                              principle(), "grounded", "A", parts, status=status, input_keys=("a", "b"))


def factory(c):
    return Rule(c.key, ("a", "b"), c.output[0], "q?", principle(),
                lambda v: v["a"] / v["b"], lambda v, y: y * v["b"] == v["a"],
                operator="ratio",
                field=Field(c.output[1], c.output[0], "part"))


def samples(c):
    return {p: {p.source: ({"a": n, "b": 2}, n / 2)} for n, p in enumerate(c.partitions, 1)}


def approved(manager):
    proposal = candidate("proposed")
    return manager.trial(proposal, factory, samples(proposal))


def base():
    return Lantern((Axis("a", "qa"), Axis("b", "qb")), version="v0")


class OperationActivationTests(unittest.TestCase):
    def test_trial_required_and_compiled_binding_checked(self):
        manager = OperationActivationManager(base())
        proposal = candidate("proposed")
        with self.assertRaises(ValueError):
            manager.activate(candidate(), factory, version="v1")
        for changes in ({"principle": replace(principle(), source="other")},
                        {"inputs": ("b", "a")}, {"operator": "difference"}):
            with self.assertRaises(ValueError):
                manager.trial(proposal, lambda c: replace(factory(c), **changes), samples(proposal))
        passed = approved(manager)
        with self.assertRaises(ValueError):
            manager.activate(OperationCandidate.from_dict(passed.to_dict()), factory, version="v1")
        manager.activate(passed, factory, version="v1")

    def test_overlap_failure_retrial_and_version_replay(self):
        from lantern import Task
        manager = OperationActivationManager(base())
        proposal = candidate("proposed")
        rows = samples(proposal)
        fit, val = proposal.partitions
        with self.assertRaises(ValueError):
            manager.trial(proposal, factory, {fit: rows[fit], val: rows[fit]})
        failed = manager.trial(proposal, factory, {fit: rows[fit], val: {"x": ({"a": 1, "b": 2}, 2)}})
        self.assertEqual(failed.status, "dormant")
        graded = manager.trial(failed, factory, rows)
        manager.activate(graded, factory, version="v1")
        first = manager.withdraw("v1", reason="source")
        with self.assertRaises(ValueError):
            manager.trial(proposal, factory, rows, parent="v1")
        with self.assertRaises(KeyError):
            manager.trial(proposal, factory, rows, parent="typo")
        manager.activate(approved(manager), factory, version="v2", owner="v1")
        self.assertEqual(manager.withdraw("v1", reason="again"), first)
        registry = {v: (proposal, factory, rows) for v in ("v1", "v2")}
        payload = json.loads(json.dumps(manager.export_bundle()))
        restored = OperationActivationManager.restore_bundle(base(), payload, registry)
        with self.assertRaises(ValueError):
            restored.active_domain("v1")
        result = restored.resolve("v1").run(Task("case", ("candidate_ratio",)), {"a": 4, "b": 2})
        self.assertEqual(result.answers["candidate_ratio"], 2.0)
        payload["records"][0]["trial_digest"] = "wrong"
        with self.assertRaises(ValueError):
            OperationActivationManager.restore_bundle(base(), payload, registry)

    def test_unvalidated_candidate_is_rejected(self):
        manager = OperationActivationManager(base())
        for status in ("proposed", "dormant", "rejected"):
            with self.subTest(status=status), self.assertRaises(ValueError):
                manager.activate(candidate(status), factory, version="v" + status)

    def test_observed_conflict_to_proposal_to_local_activation(self):
        from lantern import Task, generate_candidates, reduce_conditions
        from lantern.framework import triggers_from_reduction
        from lantern.tests.evaluation.test_partition_identity import table
        from lantern.tests.operations.test_operation_triggers import fields
        reduction = reduce_conditions(table(validation=(2, 2, 1, 1, 0, 0, 0, 0)),
                                      objective="validated", projected=(1,))
        self.assertEqual(reduction.status, "validation_conflict")
        triggers = triggers_from_reduction(reduction)
        proposals = generate_candidates(triggers, fields(), (principle(),),
                                        (reduction.fit_partition, reduction.validation_partition),
                                        bindings={"shape": ("difference",)})
        proposal = proposals[0].candidate
        self.assertIn(reduction.fingerprint, proposal.rationale)
        self.assertEqual(proposal.input_keys, ("a", "b"))
        def difference(c):
            return Rule(c.key, c.input_keys, c.output[0], "difference?", c.principle,
                        lambda v: v["a"] - v["b"], lambda v, y: y+v["b"] == v["a"],
                        operator="difference", field=Field("mm", c.output[0], "part"))
        rows = {p: {p.source: ({"a": n, "b": 1}, n-1)}
                for n, p in enumerate(proposal.partitions, 1)}
        manager = OperationActivationManager(base())
        graded = manager.trial(proposal, difference, rows)
        app = manager.activate(graded, difference, version="v1")
        result = app.run(Task("case", (proposal.output[0],)), {"a": 5, "b": 3})
        self.assertEqual(result.answers[proposal.output[0]], 2)

    def test_activation_creates_new_version_and_keeps_base(self):
        manager = OperationActivationManager(base())
        v1 = manager.activate(approved(manager), factory, version="v1", owner="coder")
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
        proposal = candidate("proposed")
        with self.assertRaises(ValueError):
            manager.trial(proposal, bad_factory, samples(proposal))

    def test_withdrawal_keeps_replay_and_refusal_history(self):
        manager = OperationActivationManager(base())
        manager.activate(approved(manager), factory, version="v1")
        record = manager.withdraw("v1", reason="source_retracted")
        self.assertEqual((record.status, record.parent), ("withdrawn", "v0"))
        self.assertEqual(manager.status_of("v1"), "withdrawn")
        self.assertEqual(manager.resolve("v1").version, "v1")
        self.assertIn("shape_ratio", manager.resolve("v1").rules)
        self.assertEqual(manager.candidate("v1").principle.key, "shape")

    def test_generation_monotonic_and_export_callback_free(self):
        manager = OperationActivationManager(base())
        manager.activate(approved(manager), factory, version="v1")
        manager.withdraw("v1", reason="r")
        records = manager.describe()
        self.assertEqual([r["generation"] for r in records], [1, 2])
        self.assertNotIn("derive", str(records))
        self.assertNotIn("verify", str(records))

    def test_duplicate_version_and_non_factory_rejected(self):
        manager = OperationActivationManager(base())
        manager.activate(approved(manager), factory, version="v1")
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
