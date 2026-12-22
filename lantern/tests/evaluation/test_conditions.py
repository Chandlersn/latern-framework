"""Tests for preserving a relation with fixed and adaptive condition sets."""

from dataclasses import replace
from itertools import combinations
import json
import unittest

from lantern import Projection
from lantern.framework import Recut, RiskTable, calibrate_candidate, plan_conditions, reduce_conditions


def table(errors, validation=None, counts=(10,)*8):
    cuts = tuple(Recut(i+1, Projection("cut", f"x{i}", threshold=0), 0) for i in range(3))
    validation = errors if validation is None else validation
    return RiskTable(cuts, counts, tuple(errors), counts, tuple(validation), (), 0.)


class TestConditionReduction(unittest.TestCase):
    def test_fixed_and_adaptive_forms_preserve_exact_values(self):
        # The first condition settles the low branch. The second is needed only
        # after the high branch. The third never changes the exact result.
        result = reduce_conditions(table((0, 0, 0, 0, 1, 1, 2, 2)), objective="exact")
        self.assertEqual((result.status, result.retained, result.omitted), ("ready", (1, 2), (3,)))
        self.assertEqual((result.fixed_average, result.adaptive_average), (2., 1.5))
        self.assertEqual((result.tree.condition, result.tree.leaves), (1, 3))
        self.assertEqual(result.tree.children[0][1].condition, None)
        self.assertEqual(result.tree.children[1][1].condition, 2)
        self.assertEqual(result.next_condition({}), 1)
        self.assertIsNone(result.next_condition({1: 0}))
        self.assertEqual(result.next_condition({1: 1}), 2)
        self.assertEqual(result.label_for({1: 0}), "0")
        self.assertEqual(result.label_for({1: 1}), None)
        self.assertEqual(result.label_for({1: 1, 2: 0}), "1/10")
        with self.assertRaises(ValueError):
            result.next_condition({1: 2})
        self.assertNotIn("_fit_exact", json.dumps(result.to_dict()))

    def test_sign_can_drop_magnitude_while_exact_cannot(self):
        exact = reduce_conditions(table((1, 2, 2, 3, 1, 2, 2, 3)), objective="exact")
        signs = reduce_conditions(table((1, 2, 2, 3, 1, 2, 2, 3)), objective="sign")
        self.assertEqual(exact.retained, (2, 3))
        self.assertEqual((signs.retained, signs.groups[0].label), ((), "1"))
        self.assertEqual(signs.omitted, (1, 2, 3))

    def test_exact_comparison_uses_cell_fractions(self):
        counts = (2, 4, 6, 8, 2, 4, 6, 8)
        errors = (1, 2, 3, 4, 1, 2, 3, 4)
        result = reduce_conditions(table(errors, counts=counts), objective="exact", min_support=1)
        self.assertEqual(result.retained, ())
        self.assertEqual(result.groups[0].label, "1/2")

    def test_fixed_subset_is_minimal_by_exhaustive_smaller_subsets(self):
        values = (0, 0, 1, 2, 0, 1, 1, 2)
        result = reduce_conditions(table(values), objective="exact")
        conditions = result.all_conditions
        for size in range(len(result.retained)):
            for subset in combinations(conditions, size):
                positions = [conditions.index(q) for q in subset]
                cells = {}
                for outcome in result.outcomes:
                    code = tuple(outcome.bits[i] for i in positions)
                    cells.setdefault(code, set()).add(outcome.fit_value)
                self.assertTrue(any(len(labels) > 1 for labels in cells.values()))

    def test_condition_budget_balances_explicit_value_and_cost(self):
        reduction = reduce_conditions(table((0, 0, 0, 0, 1, 1, 2, 2)), objective="exact")
        candidates = (reduction.candidate("wide", 10, cost=2),
                      reduction.candidate("low", 6, cost=1),
                      reduction.candidate("mid", 5, cost=1))
        plan = plan_conditions(candidates, 2)
        self.assertEqual((plan.selected, plan.spent, plan.value), (("low", "mid"), 2, 11.))
        self.assertEqual(dict(plan.reasons)["wide"], "deferred")

    def test_condition_candidate_fingerprint_includes_source_scope(self):
        reduction = reduce_conditions(table((0, 0, 0, 0, 1, 1, 2, 2)), objective="exact")
        left = reduction.candidate("same", 2, source_scope="left")
        right = reduction.candidate("same", 2, source_scope="right")
        self.assertNotEqual(left.fingerprint, right.fingerprint)
        self.assertEqual(left.to_dict()["source_scope"], "left")
        self.assertEqual(left.to_dict()["reduction_fingerprint"], reduction.fingerprint)

    def test_condition_budget_rejects_unvalidated_and_incomplete_search(self):
        reduction = reduce_conditions(table((0, 0, 0, 0, 1, 1, 2, 2)), objective="exact")
        bad = replace(reduction, status="validation_conflict")
        unavailable = bad.candidate("bad", 100, cost=1)
        good = reduction.candidate("good", 2, cost=1)
        rejected = plan_conditions((unavailable, good), 1)
        self.assertEqual(rejected.selected, ("good",))
        limited = plan_conditions((good, reduction.candidate("other", 3, cost=1)),
                                  1, search_limit=1)
        self.assertEqual((limited.selected, limited.complete), ((), False))
        self.assertEqual(dict(limited.reasons)["good"], "search_limit")

    def test_validated_mode_rejects_a_direction_flip(self):
        result = reduce_conditions(table((1, 2, 2, 3, 1, 2, 2, 3),
                                         (1, 2, 2, 3, 1, 2, 1, 0)),
                                   objective="validated")
        self.assertEqual(result.status, "validation_conflict")
        self.assertIn(7, result.validation_conflicts)
        self.assertEqual(result.retained, (1, 2, 3))

    def test_support_and_search_stop_are_explicit(self):
        sparse = reduce_conditions(table((1, 2, 2, 3, 1, 2, 2, 3),
                                          counts=(3,)*8), objective="sign")
        self.assertEqual(sparse.status, "insufficient_support")
        stopped = reduce_conditions(table((0, 0, 0, 0, 1, 2, 1, 2)),
                                    objective="exact", search_limit=1)
        self.assertEqual(stopped.status, "search_limit")
        self.assertEqual(stopped.retained, (1, 2, 3))
        self.assertFalse(stopped.tree_complete)
        self.assertGreaterEqual(stopped.tree_states, 1)

    def test_projected_relation_keeps_the_unprojected_conditions(self):
        result = reduce_conditions(table((0, 8, 8, 0, 8, 0, 0, 8),
                                          counts=(16,)*8),
                                   projected=(1,), objective="sign")
        self.assertEqual(result.all_conditions, (2, 3))
        self.assertEqual(result.retained, (2, 3))
        self.assertEqual([x.fit_sign for x in result.outcomes], [1, -1, -1, 1])
        self.assertEqual(result.outcomes[0].fit_support, 16)
        self.assertEqual(result, table((0, 8, 8, 0, 8, 0, 0, 8),
                                       counts=(16,)*8).reduce_conditions(
                                           projected=(1,), objective="sign"))


class TestCandidateCalibration(unittest.TestCase):
    """Generated benefits come from frozen fit/validation material only."""

    def test_calibration_is_deterministic_and_carries_provenance(self):
        reduction = reduce_conditions(table((0, 0, 0, 0, 1, 1, 2, 2)), objective="exact")
        a = calibrate_candidate("wide", reduction, cost=2)
        b = calibrate_candidate("wide", reduction, cost=2)
        self.assertEqual((a.value, a.fingerprint), (b.value, b.fingerprint))
        self.assertEqual(a.value_formula, "validation_agreement_times_distinction")
        self.assertEqual(a.value_partitions, ("fit", "validation"))
        self.assertEqual(a.value_support, 80)
        self.assertAlmostEqual(a.value_uncertainty, 0.1)
        self.assertEqual(a.status, "ready")
        self.assertGreater(a.value, 0)

    def test_direction_flip_makes_candidate_unavailable_and_unrankable(self):
        reduction = reduce_conditions(table((1, 2, 2, 3, 1, 2, 2, 3),
                                            (1, 2, 2, 3, 1, 2, 1, 0)),
                                      objective="validated")
        candidate = calibrate_candidate("conflict", reduction)
        self.assertEqual(reduction.status, "validation_conflict")
        self.assertEqual(candidate.status, "unavailable")
        self.assertEqual(candidate.value, 0.0)
        self.assertEqual(plan_conditions((candidate,), 5).selected, ())

    def test_insufficient_support_makes_candidate_unavailable(self):
        reduction = reduce_conditions(table((1, 2, 2, 3, 1, 2, 2, 3), counts=(3,)*8),
                                      objective="sign")
        candidate = calibrate_candidate("sparse", reduction)
        self.assertEqual(candidate.status, "unavailable")
        self.assertEqual(candidate.value, 0.0)

    def test_generator_has_no_label_input_channel(self):
        # Structural guarantee: calibrate_candidate accepts only a frozen
        # reduction plus identity/cost, so held-out labels cannot enter at all.
        import inspect
        params = inspect.signature(calibrate_candidate).parameters
        self.assertNotIn("labels", params)
        self.assertNotIn("rows", params)
        self.assertNotIn("held", params)

    def test_generated_value_does_not_depend_on_allocation_or_caller_hint(self):
        reduction = reduce_conditions(table((0, 0, 0, 0, 1, 1, 2, 2)), objective="exact")
        before = calibrate_candidate("wide", reduction, cost=2)
        plan_conditions((before,), 1)
        after = calibrate_candidate("wide", reduction, cost=2, source_scope="scope")
        self.assertEqual(before.value, after.value)
        self.assertNotEqual(before.fingerprint, after.fingerprint)


class TestConditionRuntime(unittest.TestCase):
    """A bound tree runs through the session's own read/evidence chain."""

    def app_with_reader(self):
        from lantern import Axis, Lantern, Task
        from lantern.framework import Observation
        app = Lantern((Axis("a", "a"), Axis("b", "b"), Axis("c", "c")),
                      rules=(), version="v1")
        calls = []

        def reader(task, axis):
            calls.append(axis.key)
            return Observation("known", 1 if axis.key == "a" else 0, "probe")

        session = app.session(reader=reader)
        session._last_task = Task("probe", ("x",))
        return app, session, calls

    def reduction(self):
        return reduce_conditions(table((0, 0, 0, 0, 1, 1, 2, 2)), objective="exact")

    def test_reads_once_and_reuses_recorded_observations(self):
        from lantern.framework import Observation
        app, session, calls = self.app_with_reader()
        bound = session.condition_tree(self.reduction(), {1: "a", 2: "b", 3: "c"})
        first = bound.advance()
        self.assertEqual((first.status, first.label), ("settled", "1/10"))
        self.assertEqual((first.read, first.spent), (("a", "b"), 2))
        self.assertEqual(calls, ["a", "b"])
        # A second binding over the same session reuses both observations.
        again = session.condition_tree(self.reduction(), {1: "a", 2: "b", 3: "c"})
        second = again.advance()
        self.assertEqual((second.status, second.label, second.spent), ("settled", "1/10", 0))
        self.assertEqual((second.read, second.reused), ((), ("a", "b")))
        self.assertEqual(calls, ["a", "b"])

    def test_text_and_other_non_bits_are_not_truthy_branches(self):
        for value in ("0", "false", 2, True):
            _, session, _ = self.app_with_reader()
            session._facts["a"] = value
            bound = session.condition_tree(self.reduction(), {1: "a", 2: "b", 3: "c"})
            with self.assertRaises(ValueError):
                bound.advance()

    def test_scope_change_makes_previous_binding_stale(self):
        from lantern import Task
        app, session, calls = self.app_with_reader()
        bound = session.condition_tree(self.reduction(), {1: "a", 2: "b", 3: "c"})
        self.assertEqual(bound.scope, ("v1", "probe", "1"))
        session._last_task = Task("probe", ("x",), revision="2")
        stale = bound.advance()
        self.assertEqual((stale.status, stale.reason), ("stale", "scope_changed"))
        self.assertEqual(calls, [])

    def test_unbound_condition_reports_reason_after_bound_read(self):
        app, session, calls = self.app_with_reader()
        bound = session.condition_tree(self.reduction(), {1: "a"})
        step = bound.advance()
        # Condition 1 is bound and read; the next branch (2) is unbound.
        self.assertEqual((step.status, step.next_condition, step.reason),
                         ("unbound", 2, "no_axis_binding"))
        self.assertEqual((step.read, step.spent), (("a",), 1))
        self.assertEqual(calls, ["a"])

    def test_execution_does_not_change_formal_answers_or_questions(self):
        app, session, calls = self.app_with_reader()
        before_questions = tuple(session._questions)
        before_task = session._last_task
        bound = session.condition_tree(self.reduction(), {1: "a", 2: "b", 3: "c"})
        step = bound.advance()
        self.assertEqual(step.status, "settled")
        # New condition answers become ordinary observations in the evidence
        # chain, but no formal question, task or answer is created or changed.
        self.assertEqual(tuple(session._questions), before_questions)
        self.assertIs(session._last_task, before_task)
        self.assertEqual(set(session._observations), {"a", "b"})


if __name__ == "__main__":
    unittest.main()
