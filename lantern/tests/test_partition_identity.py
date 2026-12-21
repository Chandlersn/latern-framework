"""Validation independence needs material identity, not just two tables."""

from dataclasses import replace
import unittest

from .. import PartitionIdentity, Projection, partition_independence
from ..framework import Recut, RiskTable, reduce_conditions


FIT = PartitionIdentity("dataset-A", "v1", "split-fit")
VAL_INTERNAL = PartitionIdentity("dataset-A", "v1", "split-validation")
VAL_INDEPENDENT = PartitionIdentity("dataset-B", "v1", "split-validation")


def table(validation=None, fit_partition=FIT, validation_partition=VAL_INDEPENDENT):
    cuts = tuple(Recut(i + 1, Projection("cut", f"x{i}", threshold=0), 0) for i in range(3))
    counts = (10,) * 8
    errors = (0, 0, 0, 0, 1, 1, 2, 2)
    validation = errors if validation is None else validation
    return RiskTable(cuts, counts, errors, counts, tuple(validation), (), 0.0,
                     fit_partition, validation_partition, None)


class PartitionIdentityTests(unittest.TestCase):
    def test_classification(self):
        self.assertEqual(partition_independence(FIT, VAL_INDEPENDENT)[0], "independent")
        self.assertEqual(partition_independence(FIT, VAL_INTERNAL)[0], "internal")
        self.assertEqual(partition_independence(FIT, None)[0], "unknown")
        self.assertEqual(partition_independence(None, VAL_INDEPENDENT)[0], "unknown")

    def test_identity_requires_nonempty_parts(self):
        for source, version, fingerprint in (
            (" ", "1", "f"), ("s", "", "f"), ("s", "1", " "),
        ):
            with self.assertRaises(ValueError):
                PartitionIdentity(source, version, fingerprint)

    def test_risk_table_rejects_non_partition_values(self):
        base = table()
        with self.assertRaises(TypeError):
            replace(base, fit_partition="dataset-A")

    def test_independent_validation_is_accepted(self):
        result = reduce_conditions(table(), objective="validated")
        self.assertEqual(result.status, "validated")
        self.assertEqual((result.validation_independence, result.validation_source),
                         ("independent", "dataset-A|dataset-B"))

    def test_internal_validation_is_downgraded_unless_explicitly_allowed(self):
        internal = table(validation_partition=VAL_INTERNAL)
        result = reduce_conditions(internal, objective="validated")
        self.assertEqual(result.status, "validation_internal")
        self.assertEqual(result.validation_independence, "internal")
        allowed = reduce_conditions(internal, objective="validated",
                                    allow_internal_validation=True)
        self.assertEqual(allowed.status, "validated")

    def test_unknown_identity_is_downgraded(self):
        unlabelled = RiskTable(
            tuple(Recut(i + 1, Projection("cut", f"x{i}", threshold=0), 0) for i in range(3)),
            (10,) * 8, (0, 0, 0, 0, 1, 1, 2, 2), (10,) * 8,
            (0, 0, 0, 0, 1, 1, 2, 2), (), 0.0,
        )
        result = reduce_conditions(unlabelled, objective="validated")
        self.assertEqual(result.status, "validation_independence_unknown")
        self.assertEqual(result.validation_source, "unlabelled")

    def test_same_source_different_fingerprint_is_still_internal(self):
        overlap = PartitionIdentity("dataset-A", "v1", "split-overlap")
        result = reduce_conditions(table(validation_partition=overlap), objective="validated")
        self.assertEqual(result.status, "validation_internal")

    def test_partition_identity_changes_reduction_fingerprint(self):
        first = reduce_conditions(table(), objective="validated")
        second = reduce_conditions(
            table(validation_partition=PartitionIdentity("dataset-C", "v1", "split-validation")),
            objective="validated")
        self.assertNotEqual(first.fingerprint, second.fingerprint)


if __name__ == "__main__":
    unittest.main()
