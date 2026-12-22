"""Operation candidates arise only from observed gaps, then pass evidence gates."""

from dataclasses import replace
import unittest

from lantern import (Field, OperationCandidate, OperationTrigger, PartitionIdentity,
                Principle, benefit_eligible, generate_candidates, grade_candidate)
from lantern.framework.operations.operation_triggers import (TriggeredCandidate, TRIGGER_TEMPLATES,
                                             triggers_from_findings, triggers_from_reduction)


def principle(key="shape"):
    return Principle(key, "morphometry", "same part scales", "same unit",
                     "ratio stable", "ratio changes", "doi:shape")


def fields():
    return {
        "a": Field("mm", "longitudinal", "part"),
        "b": Field("mm", "transverse", "part"),
        "c": Field("mm", "diameter", "part"),
    }


def partitions():
    return (PartitionIdentity("A", "1", "fit"), PartitionIdentity("B", "1", "val"))


class OperationTriggerTests(unittest.TestCase):
    def test_slot_binding_determinism_and_held_out_independence(self):
        from dataclasses import replace
        required = (fields()["c"], fields()["a"])
        trigger = OperationTrigger("projection_collision", "g", "ref", required)
        def generate(inputs):
            return generate_candidates([trigger], inputs, [principle()], partitions(),
                                       bindings={"shape": ("ratio",)})
        items = generate(fields())
        self.assertEqual(items, generate(dict(reversed(list(fields().items())))))
        self.assertEqual(len(items), 1)
        item = items[0].candidate
        self.assertEqual(item.input_keys, ("c", "a"))
        self.assertEqual(item.output[1], "coefficient")
        self.assertFalse(generate({"a": fields()["a"], "b": fields()["b"]}))
        def grade(c, test):
            return grade_candidate(c, fit_gain=1, validation_gain=1, test_gain=test,
                                   direction_consistent=True)
        self.assertEqual(grade(item, 0), grade(item, -1))
        self.assertEqual(grade(replace(item, status="superseded"), 0).status, "superseded")
        with self.assertRaises(TypeError):
            grade_candidate(item, direction_consistent="false")

    def test_no_trigger_no_candidate(self):
        self.assertEqual(generate_candidates((), fields(), [principle()], partitions()), ())
        # A trigger without partition identity cannot establish independent
        # validation, so generation refuses instead of emitting a weak candidate.
        with self.assertRaises(ValueError):
            generate_candidates([OperationTrigger(
                "projection_collision", "g", "e")], fields(), [principle()], ())

    def test_trigger_catalog_is_narrow(self):
        self.assertEqual(TRIGGER_TEMPLATES["projection_collision"], ("ratio", "difference"))
        self.assertEqual(TRIGGER_TEMPLATES["validation_conflict"], ("cut", "difference"))
        with self.assertRaises(ValueError):
            OperationTrigger("free_invention", "g", "e")

    def test_candidate_traces_to_trigger_and_principle(self):
        trigger = OperationTrigger("projection_collision", "goal-1", "collision:7")
        items = generate_candidates([trigger], fields(), [principle()], partitions())
        self.assertTrue(items)
        for item in items:
            self.assertIsInstance(item, TriggeredCandidate)
            self.assertEqual(item.trigger, trigger)
            self.assertEqual(item.candidate.principle.key, "shape")
            self.assertIn("collision:7", item.candidate.rationale)

    def test_only_approved_templates_per_trigger(self):
        trigger = OperationTrigger("validation_conflict", "g", "v")
        items = generate_candidates([trigger], fields(), [principle()], partitions())
        self.assertTrue(all(i.candidate.template in ("cut", "difference") for i in items))

    def test_duplicate_operator_is_retained_as_rejected_record(self):
        op = type("Op", (), {"key": "ratio", "inputs": (("longitudinal", "mm"),
                  ("transverse", "mm")), "output": ("candidate_ratio", "coefficient")})()
        trigger = OperationTrigger("projection_collision", "g", "e")
        items = generate_candidates([trigger], fields(), [principle()], partitions(), (op,))
        ratios = [i for i in items if i.candidate.template == "ratio"]
        self.assertTrue(ratios)
        self.assertTrue(any(not i.accepted and "duplicate" in i.reason for i in ratios))

    def test_findings_map_only_known_gaps(self):
        class Finding:
            def __init__(self, goal, reason):
                self.goal, self.reason = goal, reason
        found = triggers_from_findings([Finding("g", "shared_inputs"),
                                        Finding("g", "resolved"),
                                        Finding("g", "missing"), Finding("g", "needs_evidence"),
                                        Finding("g", "projection_collision")])
        self.assertEqual([f.kind for f in found], ["shared_premise", "projection_collision"])

    def test_reduction_conflict_becomes_trigger(self):
        class Reduction:
            objective = "validated"
            validation_conflicts = (2, 5)
        self.assertEqual(triggers_from_reduction(Reduction())[0].kind, "validation_conflict")
        self.assertEqual(triggers_from_reduction(None), ())

    def test_grade_validated_dormant_and_benefit(self):
        trigger = OperationTrigger("read_saturated", "g", "e")
        candidate = generate_candidates([trigger], fields(), [principle()], partitions())[0].candidate
        passed = grade_candidate(candidate, fit_gain=1, validation_gain=1,
                                 test_gain=0, direction_consistent=True)
        self.assertEqual(passed.status, "validated")
        self.assertTrue(benefit_eligible(passed, participated=True))
        self.assertFalse(benefit_eligible(passed, participated=False))
        failed = grade_candidate(candidate, fit_gain=1, validation_gain=0)
        self.assertEqual(failed.status, "dormant")
        self.assertIn("failed:validation", failed.rejected_reason)
        self.assertFalse(benefit_eligible(failed, participated=True))

    def test_grade_does_not_touch_rejected(self):
        rejected = OperationCandidate(
            "k", "ratio", (("longitudinal", "mm"), ("transverse", "mm")),
            ("out", "coefficient"), "part", "part", principle(), "r", "s",
            partitions(), status="rejected", rejected_reason="manual")
        self.assertEqual(grade_candidate(rejected, fit_gain=1).status, "rejected")


if __name__ == "__main__":
    unittest.main()
