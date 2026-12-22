"""A uniform stop vocabulary over distinct module result contracts."""

from dataclasses import replace
import unittest

from lantern import SearchResult, stop_reason
from lantern.framework import InteractionReport, ReviewPlan
from lantern.framework.evaluation.conditions import (ConditionPlan, ConditionReduction,
                                    condition_candidate, plan_conditions, reduce_conditions)
from lantern.tests.evaluation.test_conditions import table


class SearchResultTests(unittest.TestCase):
    def test_stop_reason_groups_module_statuses_without_flattening(self):
        for status, reason in (
            ("search_limit", "limit"), ("read_limit", "limit"), ("capacity", "limit"),
            ("insufficient_support", "insufficient"), ("no_pair", "insufficient"),
            ("validation_conflict", "conflict"), ("outside", "conflict"),
            ("unavailable", "unavailable"), ("stale", "unavailable"),
            ("needs_evidence", "pending"), ("ready", "settled"),
            ("validated", "settled"), ("recursive", "settled"),
        ):
            self.assertEqual(stop_reason(status), reason)
        with self.assertRaises(ValueError):
            stop_reason("")

    def test_reduction_projection_keeps_domain_status_and_fields(self):
        reduction = reduce_conditions(table((0, 0, 0, 0, 1, 1, 2, 2)), objective="exact")
        result = SearchResult.of(reduction)
        self.assertEqual(result.domain, "conditions")
        self.assertEqual(result.status, reduction.status)
        self.assertEqual(result.candidates, reduction.candidates)
        self.assertEqual(result.search_limit, reduction.search_limit)
        self.assertEqual(result.complete, reduction.tree_complete)
        self.assertTrue(result.executable)
        # The projection does not alter the source object.
        self.assertEqual(reduction.status, "ready")
        self.assertEqual(reduction.candidates, 7)

    def test_conflict_reduction_is_not_executable(self):
        bad = reduce_conditions(table((1, 2, 2, 3, 1, 2, 2, 3),
                                      (1, 2, 2, 3, 1, 2, 1, 0)),
                                objective="validated")
        result = SearchResult.of(bad)
        self.assertEqual((result.status, result.stop_reason, result.executable),
                         ("validation_conflict", "conflict", False))

    def test_condition_plan_projection(self):
        reduction = reduce_conditions(table((0, 0, 0, 0, 1, 1, 2, 2)), objective="exact")
        plan = plan_conditions((condition_candidate("x", reduction, 2, cost=1),), 1)
        result = SearchResult.of(plan)
        self.assertEqual(result.domain, "condition_plan")
        self.assertEqual((result.complete, result.executable, result.spent), (True, True, 1))

    def test_interaction_projection(self):
        report = InteractionReport("validation_conflict", candidates=4, spent=2)
        result = SearchResult.of(report)
        self.assertEqual(result.domain, "interaction")
        self.assertEqual((result.status, result.stop_reason, result.executable),
                         ("validation_conflict", "conflict", False))
        self.assertEqual((result.candidates, result.spent), (4, 2))

    def test_review_plan_projection(self):
        plan = ReviewPlan(2, 1, "detected", 1, 0, 0, 1, 0, (0,), ("selected",), (), ())
        result = SearchResult.of(plan)
        self.assertEqual(result.domain, "review")
        self.assertEqual((result.complete, result.executable), (True, True))
        fallback = replace(plan, fallback=True, fallback_reason="question_changed")
        result = SearchResult.of(fallback)
        self.assertEqual((result.status, result.stop_reason, result.complete),
                         ("fallback", "settled", False))

    def test_unsupported_object_returns_none(self):
        self.assertIsNone(SearchResult.of(object()))


if __name__ == "__main__":
    unittest.main()
