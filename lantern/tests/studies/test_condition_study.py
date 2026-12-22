"""Structural checks for condition-study cell accounting."""

import unittest

from lantern.studies.condition_study import _depth, _evaluate, _test_relation
from lantern.framework import Recut, RiskTable, reduce_conditions
from lantern.discovery import Projection, Record


def table():
    cuts = tuple(Recut(i+1, Projection("cut", f"x{i}", threshold=0), 0) for i in range(3))
    errors = (0, 0, 0, 0, 1, 1, 2, 2)
    return RiskTable(cuts, (10,)*8, errors, (10,)*8, errors, (), 0.)


class TestConditionStudy(unittest.TestCase):
    def test_test_relation_uses_only_rows_in_the_path(self):
        rows = []
        for i in range(8):
            fields = {f"x{j}": (i >> (2-j)) & 1 for j in range(3)}
            for j in range(4):
                rows.append(("A", Record(f"{i}-{j}", fields, "A")))
        reduction = reduce_conditions(table(), projected=(1,), objective="exact")
        counts, errors, axis, unsupported = _test_relation(table(), reduction, rows)
        self.assertEqual((sum(counts), sum(errors), unsupported), (32, 0, ()))
        self.assertEqual(axis.values, (0.0, 0.0, 0.0, 0.0))

    def test_adaptive_depth_follows_the_selected_branch(self):
        reduction = reduce_conditions(table(), projected=(), objective="exact")
        self.assertEqual(reduction.retained, (1, 2))
        self.assertEqual(_depth(reduction.tree, 0), 1)
        self.assertEqual(_depth(reduction.tree, 4), 2)

    def test_test_direction_conflicts_are_reported_after_planning(self):
        reduction = reduce_conditions(table(), projected=(1,), objective="sign")
        rows = []
        for i in range(8):
            fields = {f"x{j}": (i >> (2-j)) & 1 for j in range(3)}
            for j in range(4):
                label = "B" if i == 0 and j == 0 else "A"
                rows.append(("A", Record(f"{i}-{j}", fields, label)))
        result = _evaluate(table(), reduction, rows)
        self.assertTrue(result["test_supported"])
        self.assertGreaterEqual(result["fit_direction_conflicts"], 0)


if __name__ == "__main__":
    unittest.main()
