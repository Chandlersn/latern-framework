"""Use real projection cycles on synthetic tables, with no external approval or writes."""

from dataclasses import replace
from itertools import product
import unittest

from lantern.framework.knowledge import StopPolicy
from .question_cases import BITS, MODES, SCOPE, binding, graph_for, paired, request, run


class QuestionTests(unittest.TestCase):
    def setUp(self):
        self.anchor = binding("anchor", ("a",), lambda v: v["a"])
        self.graph = graph_for(self.anchor, binding("format", ("b",), lambda v: 0),
                               binding("status", ("c",), lambda v: v["c"]))
        self.task = request({"a": 1, "b": 1, "c": 3}, 4)
        self.policy = StopPolicy({"a": BITS, "b": (0, 1, 2, 3), "c": BITS},
                                 SCOPE, required=("a",), next_question="contrast")
        self.values = dict(a=0, b=3, c=0)

    def test_unrelated_multivalued_observation_cannot_win_by_partitioning(self):
        plan = self.graph.plan(self.task, context=SCOPE, sources={k: k for k in "abc"})
        ids = set()
        for mode in MODES:
            policy = replace(self.policy, next_question=mode)
            trial = run(self.graph, self.task, self.values, policy, plan=plan, adaptive=True)
            ids.add(trial.response.projection_id)
            attempt = trial.stopping.attempts[0]
            self.assertEqual(trial.stopping.next_question, mode)
            result = trial.response.result
            if mode in ("paths", "cost"):
                self.assertEqual((result.status, trial.comparison.read_order), ("read_limit", ("a", "b")))
                self.assertFalse(result.answers)
                continue
            self.assertEqual((attempt.evaluated, attempt.risks, attempt.question), (8, 4, "c"))
            self.assertEqual(trial.comparison.read_order, ("a", "c"))
            self.assertEqual(trial.comparison.pending_checks[0].missing, ("b",))
            self.assertEqual((result.status, result.spent), ("resolved", 4))
            self.assertEqual(result.answers, {"goal": 0})
            self.assertTrue(trial.stopping.stopped_early)
            self.assertEqual(trial.response.claims[0]["rule_refs"], ["anchor@1", "status@1"])
            last = result.cycles[-1]
            self.assertEqual((last.request_cost, last.request_optimal, last.requested), (3, False, ()))
            if mode == "contrast":
                self.assertEqual([(s.axis, s.pairs) for s in attempt.ranking], [("c", 4), ("b", 0)])
            else:
                self.assertEqual((attempt.forecast.settled, attempt.forecast.total_cost), (8, 24))
            contrary = run(self.graph, self.task, dict(self.values, c=1), policy, plan=plan, adaptive=True)
            self.assertEqual(contrary.stopping.attempts[0], attempt)
            self.assertEqual(contrary.response.result.status, "conflict")
            self.assertFalse(contrary.response.result.answers)
        self.assertEqual(len(ids), len(MODES))

    def test_cheap_influential_axis_can_leave_no_budget_to_verify_the_conflict(self):
        trial = paired(BITS, (0, 1, 1, 0), 3)
        greedy = trial("contrast", 0, 0, 1)
        self.assertEqual(greedy.comparison.read_order, ("a", "x"))
        self.assertEqual(greedy.response.result.status, "read_limit")
        self.assertFalse(greedy.response.result.answers)
        budget = trial("budget", 0, 0, 1)
        self.assertEqual(budget.comparison.read_order, ("a", "z"))
        self.assertEqual(budget.response.result.status, "conflict")
        self.assertEqual(budget.stopping.attempts[0].forecast.settled, 4)
        unknown = trial("budget", 1, 0, 0)
        self.assertEqual(unknown.response.result.status, "read_limit")
        self.assertFalse(unknown.response.result.answers)
        self.assertEqual(unknown.comparison.pending_checks[0].missing, ("x", "y"))

    def test_joint_reading_does_not_imply_a_partial_proof(self):
        trial = paired((0, 0), (0, 0, 1, 1), 7)
        consistent = trial("budget", 0, 0, 0)
        self.assertEqual(consistent.comparison.read_order, ("a", "x"))
        self.assertEqual(consistent.response.claims[0]["rule_refs"], ["anchor@1"])
        conflict = trial("budget", 1, 0, 0)
        self.assertEqual(conflict.comparison.read_order, ("a", "x", "y"))
        self.assertEqual(conflict.response.result.status, "conflict")
        self.assertEqual(conflict.response.result.spent, 5)
        # The entire remaining table predicts a conflict, but y must still be obtained.
        second = conflict.stopping.attempts[1]
        self.assertEqual((second.risks, second.cases, second.question), (4, 4, "y"))

    def test_all_readings_and_remaining_limits(self):
        trial = paired(BITS, (0, 1, 1, 0), 7)
        for x, y, z in product(BITS, repeat=3):
            for mode in MODES:
                row = trial(mode, x, y, z)
                result = row.response.result
                self.assertEqual(result.status, "conflict" if z or x != y else "resolved")
                self.assertEqual(len(row.comparison.read_order), len(set(row.comparison.read_order)))
                self.assertLessEqual(result.spent, 7)
        for rounds, budget, expected in ((1, 5, "round_limit"), (5, 1, "read_limit")):
            row = run(self.graph, request({"a": 1, "b": 1, "c": 3}, budget, rounds),
                      self.values, replace(self.policy, next_question="budget"))
            self.assertEqual(row.response.result.status, expected)
            self.assertFalse(row.response.result.answers)
            self.assertIsNone(row.stopping.attempts[0].question)

    def test_unknown_observation_is_never_a_claim_or_a_required_check(self):
        policy = replace(self.policy, next_question="budget",
                         domains={**self.policy.domains, "c": (0, 1, None)})
        values = dict(self.values, c=None)
        missing = run(self.graph, self.task, values, policy)
        self.assertEqual(missing.stopping.attempts[0].question, "c")
        self.assertEqual(missing.response.claims[0]["rule_refs"], ["anchor@1"])
        required = run(self.graph, self.task, values, replace(policy, required=("a", "c")))
        self.assertEqual(required.stopping.unmet, ("c",))
        self.assertFalse(required.response.result.answers)
        self.assertFalse(required.stopping.attempts)

    def test_limits_and_unapproved_or_incomplete_replay_revert_to_paths(self):
        budget = replace(self.policy, next_question="budget")
        for policy, expected in ((replace(budget, max_cases=7), "case_limit"),
                                 (replace(budget, domains={"c": BITS}), "missing_domain")):
            row = run(self.graph, self.task, self.values, policy)
            first = row.stopping.attempts[0]
            self.assertEqual(first.status, expected)
            self.assertIsNone(first.question)
            self.assertEqual(tuple(row.response.result.cycles[1].observed), ("b",))
        for pure, expected in ((False, "unapproved_replay"), (True, "reference_error")):
            graph = graph_for(self.anchor, binding("b", ("b",), lambda v: 0),
                              binding("c", ("c",), lambda v: 1 // (1-v["c"]), pure=pure))
            row = run(graph, self.task, self.values, budget)
            first = row.stopping.attempts[0]
            self.assertEqual(first.status, expected)
            self.assertFalse(first.question or first.ranking or first.forecast)
            self.assertEqual(row.response.result.status, "read_limit")
        task = replace(self.task, limits=replace(self.task.limits, search_limit=8, read_budget=5))
        row = run(self.graph, task, self.values, budget)
        first = row.stopping.attempts[0]
        self.assertEqual((first.selection, first.forecast.states), ("search_limit", 8))
        self.assertIsNone(first.forecast.settled)
        self.assertIsNone(first.question)
        self.assertEqual(row.response.result.status, "resolved")

    def test_forecast_does_not_grant_extra_replay_budget_or_certify_an_answer(self):
        policy = replace(self.policy, next_question="budget", max_cases=8)
        row = run(self.graph, self.task, self.values, policy)
        first, second = row.stopping.attempts
        self.assertEqual((first.forecast.settled, first.cases), (8, 8))
        self.assertEqual(second.status, "case_limit")
        self.assertEqual(row.response.result.status, "read_limit")
        self.assertFalse(row.response.result.answers)
        self.assertFalse(row.stopping.stopped_early)

    def test_policy_validation_and_full_review(self):
        with self.assertRaisesRegex(ValueError, "next_question"):
            replace(self.policy, next_question="invented")
        task = replace(self.task, limits=replace(self.task.limits, review="all", read_budget=5))
        row = run(self.graph, task, self.values, replace(self.policy, next_question="budget"))
        self.assertFalse(row.stopping.attempts)
        self.assertEqual(row.response.result.spent, 5)
