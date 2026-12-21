"""A fixed four-partition matrix keeps test labels out of development."""

import unittest

from .. import (ExperimentMatrix, ExperimentSplit, PartitionIdentity,
                StrategyResult, StrategyScore)


def partition(source):
    return PartitionIdentity(source, "1", "fp-" + source)


def split():
    return ExperimentSplit(partition("train"), partition("cal"),
                           partition("val"), partition("test"), version="v1")


class ExperimentMatrixTests(unittest.TestCase):
    def test_split_requires_four_distinct_sources(self):
        self.assertEqual(split().fingerprint, split().fingerprint)
        with self.assertRaises(ValueError):
            ExperimentSplit(partition("train"), partition("train"),
                            partition("val"), partition("test"))
        with self.assertRaises(TypeError):
            ExperimentSplit("train", partition("cal"), partition("val"), partition("test"))

    def test_split_identity_lookup(self):
        self.assertEqual(split().identity_for("test").source, "test")
        with self.assertRaises(ValueError):
            split().identity_for("unknown")

    def test_result_contract(self):
        result = StrategyResult("base", 0.8, read_cost=5, check_cost=2,
                                model_role="rank")
        self.assertEqual(result.total_cost, 7)
        for changes in (dict(coverage=1.5), dict(read_cost=-1),
                        dict(model_role="write"), dict(model_requests=1.2)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                StrategyResult(**{**dict(strategy="x", coverage=0.5), **changes})

    def test_test_labels_only_enter_at_finalize(self):
        matrix = ExperimentMatrix(split())
        matrix.record(StrategyResult("base", 0.8))
        matrix.record(StrategyResult("candidate", 0.85))
        report = matrix.finalize([
            StrategyScore("base", 80, 100), StrategyScore("candidate", 88, 100)])
        self.assertTrue(report["test_isolated"])
        self.assertTrue(report["model_cannot_write_answer"])
        self.assertEqual(report["best"], "candidate")
        self.assertEqual(report["comparison"][0]["test_accuracy"], 0.8)

    def test_best_prefers_accuracy_then_cost(self):
        matrix = ExperimentMatrix(split())
        matrix.record(StrategyResult("cheap", 0.7, read_cost=1))
        matrix.record(StrategyResult("costly", 0.7, read_cost=9))
        report = matrix.finalize([
            StrategyScore("cheap", 70, 100), StrategyScore("costly", 70, 100)])
        self.assertEqual(report["best"], "cheap")

    def test_finalize_requires_exact_strategy_match(self):
        matrix = ExperimentMatrix(split())
        matrix.record(StrategyResult("base", 0.8))
        with self.assertRaises(ValueError):
            matrix.finalize([StrategyScore("other", 80, 100)])
        with self.assertRaises(ValueError):
            matrix.finalize([])

    def test_matrix_is_single_use(self):
        matrix = ExperimentMatrix(split())
        matrix.record(StrategyResult("base", 0.8))
        matrix.finalize([StrategyScore("base", 80, 100)])
        with self.assertRaises(ValueError):
            matrix.record(StrategyResult("late", 0.9))
        with self.assertRaises(ValueError):
            matrix.finalize([StrategyScore("base", 80, 100)])

    def test_duplicate_strategy_rejected(self):
        matrix = ExperimentMatrix(split())
        matrix.record(StrategyResult("base", 0.8))
        with self.assertRaises(ValueError):
            matrix.record(StrategyResult("base", 0.9))

    def test_score_bounds(self):
        with self.assertRaises(ValueError):
            StrategyScore("x", 11, 10)
        with self.assertRaises(ValueError):
            StrategyScore("x", 5, 10, false_negative=-1)


if __name__ == "__main__":
    unittest.main()
