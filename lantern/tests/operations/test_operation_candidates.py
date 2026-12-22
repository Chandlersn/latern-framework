"""Operation candidates stay inert until static and evidence gates pass."""

from dataclasses import replace
import json
import unittest

from lantern import OperationCandidate, PartitionIdentity, Principle, review_candidate
from lantern.framework import APPROVED_TEMPLATES
from lantern.framework.bindings import Operator


def principle(key="shape"):
    return Principle(key, "morphometry", "same part scales", "same unit and part",
                     "ratio stays stable", "ratio changes under scaling", "doi:shape")


def candidate(**changes):
    values = dict(
        key="shape_ratio",
        template="ratio",
        inputs=(("longitudinal", "mm"), ("transverse", "mm")),
        output=("shape_index", "coefficient"),
        input_scope="part",
        output_scope="part",
        principle=principle(),
        rationale="registered morphometry principle",
        source_scope="dataset-A",
        partitions=(PartitionIdentity("A", "1", "fit"), PartitionIdentity("B", "1", "val")),
    )
    values.update(changes)
    return OperationCandidate(**values)


class OperationCandidateTests(unittest.TestCase):
    def test_candidate_is_inert_and_portable(self):
        item = candidate()
        payload = json.dumps(item.to_dict())
        self.assertNotIn("derive", payload)
        self.assertNotIn("verify", payload)
        self.assertNotIn("applies", payload)
        self.assertFalse(any(callable(v) for v in item.__dict__.values()))

    def test_candidate_replays_from_exported_data(self):
        original = candidate()
        restored = OperationCandidate.from_dict(json.loads(json.dumps(original.to_dict())))
        self.assertEqual(restored.fingerprint, original.fingerprint)
        with self.assertRaises(TypeError):
            OperationCandidate.from_dict("not a mapping")

    def test_rejects_unapproved_template(self):
        with self.assertRaises(ValueError):
            candidate(template="eval")

    def test_rejects_missing_grounding(self):
        with self.assertRaises(ValueError):
            candidate(principle="shape")
        with self.assertRaises(ValueError):
            candidate(source_scope=" ")
        with self.assertRaises(ValueError):
            candidate(rationale="")

    def test_rejects_bad_slots_and_units(self):
        for changes in (
            dict(inputs=(("length", "mm"),)), dict(output=("shape_index", "mm")),
            dict(inputs=()), dict(inputs=(("longitudinal",),)),
            dict(inputs=(("longitudinal", "mm"), ("transverse", "kg"))),
            dict(output=("shape_index", "")),
            dict(input_scope=" "),
        ):
            with self.subTest(changes=changes), self.assertRaises((ValueError, TypeError)):
                candidate(**changes)

    def test_rejects_single_source_partitions(self):
        same_source = (
            PartitionIdentity("A", "1", "fit"),
            PartitionIdentity("A", "1", "val"),
        )
        with self.assertRaises(ValueError):
            candidate(partitions=same_source)

    def test_fingerprint_is_stable_and_sensitive(self):
        self.assertEqual(candidate().fingerprint, candidate().fingerprint)
        self.assertNotEqual(candidate().fingerprint,
                            candidate(rationale="different reason").fingerprint)
        self.assertNotEqual(candidate().fingerprint,
                            candidate(input_scope="other").fingerprint)

    def test_approved_templates_are_fixed(self):
        self.assertEqual(APPROVED_TEMPLATES,
                         ("ratio", "difference", "product", "order", "before", "is", "cut"))

    def test_review_accepts_grounded_candidate(self):
        review = review_candidate(candidate())
        self.assertEqual(review.status, "accepted")
        self.assertEqual(review.reasons, ())

    def test_review_flags_rejected_and_superseded(self):
        self.assertEqual(review_candidate(candidate(status="rejected")).status, "rejected")
        self.assertEqual(review_candidate(candidate(status="superseded")).status, "rejected")

    def test_equivalent_operator_is_duplicate_not_new_discovery(self):
        op = Operator("ratio", (("longitudinal", "mm"), ("transverse", "mm")),
                      ("shape_index", "coefficient"), "shape?", principle(),
                      lambda v: None, lambda v, y: True)
        review = review_candidate(candidate(), (op,))
        self.assertEqual(review.status, "duplicate")
        self.assertEqual(review.equivalent_operators, ("ratio",))

    def test_different_template_is_not_duplicate(self):
        op = Operator("ratio", (("longitudinal", "mm"), ("transverse", "mm")),
                      ("shape_index", "coefficient"), "shape?", principle(),
                      lambda v: None, lambda v, y: True)
        review = review_candidate(candidate(template="product", output=("area", "mm*mm")), (op,))
        self.assertEqual(review.status, "accepted")


if __name__ == "__main__":
    unittest.main()
