"""Reusing deterministic local cases must not promote simulated evidence."""

from dataclasses import replace
from math import copysign
from unittest import TestCase
from unittest.mock import patch

from lantern.framework import Observation
from lantern.framework.knowledge import Behavior, StopPolicy, stopping
from .question_cases import BITS, SCOPE, binding, graph_for, paired, request, run
from .replay_cases import _arms, _trace


class CaseReuseTests(TestCase):
    def setUp(self):
        self.task = request({"a": 1, "b": 1, "c": 3}, 4)
        self.policy = StopPolicy({"a": BITS, "b": (0, 1, 2, 3), "c": BITS}, SCOPE,
                                 required=("a",), next_question="budget", max_cases=8, reuse_cases=True)
        self.anchor = binding("anchor", ("a",), lambda x: x["a"])
        self.unrelated = binding("b", ("b",), lambda x: 0)
        self.graph = graph_for(self.anchor, self.unrelated, binding("c", ("c",), lambda x: x["c"]))
        self.values = dict(a=0, b=0, c=0)

    def test_an_eight_case_limit_can_cover_the_next_four_rows(self):
        with patch.object(stopping, "review_case", wraps=stopping.review_case) as evaluate:
            row = run(self.graph, self.task, self.values, self.policy)
        first, second = row.stopping.attempts
        self.assertEqual(evaluate.call_count, 8)
        self.assertEqual((first.evaluated, first.reused), (8, 0))
        self.assertEqual((second.cases, second.evaluated, second.reused), (4, 0, 4))
        self.assertTrue(row.stopping.stopped_early)
        self.assertEqual(row.response.result.answers, {"goal": 0})
        self.assertEqual([r["axis"] for r in row.response.evidence], ["a", "c"])
        self.assertEqual(row.response.claims[0]["rule_refs"], ["anchor@1", "c@1"])
        self.assertEqual(row.response.result.spent, 4)
        self.assertTrue(row.stopping.reuse_cases)
        off = run(self.graph, self.task, self.values, replace(self.policy, reuse_cases=False))
        self.assertNotEqual(row.stopping.policy_digest, off.stopping.policy_digest)
        self.assertEqual(off.response.result.status, "read_limit")
        self.assertFalse(off.response.result.answers)
        self.assertEqual(off.stopping.attempts[1].status, "case_limit")

    def test_rebuild_conflict_requirements_after_a_partial_read(self):
        single, joint = (0, 0), (0, 0, 0, 1)
        trial = paired(single, joint, 5)
        for y in BITS:
            arms = dict(_arms(trial, 1, y, 0))
            row = arms["reuse"]
            self.assertEqual(_trace(row, single, joint, 5, 1, y, 0, "reuse"),
                             _trace(arms["baseline"], single, joint, 5, 1, y, 0, "baseline"))
            self.assertEqual(row.comparison.read_order, ("a", "x", "y"))
            self.assertEqual(arms["limited"].response.result.status, "read_limit")
            first, second, *tail = row.stopping.attempts
            self.assertEqual((first.question, second.question), ("x", "y"))
            self.assertEqual((second.reused, second.evaluated), (4, 0))
            self.assertNotIn("x", second.hypothetical)
            self.assertEqual(row.response.result.status, "conflict" if y else "resolved")
            self.assertEqual([a.reused for a in tail], [] if y else [2])

    def test_identical_risks_do_not_identify_the_remaining_evidence(self):
        # x=1 fixes x OR y, but the approved two-input rule still needs y.
        trial = paired((0, 0), (0, 1, 1, 1), 5)
        arms = dict(_arms(trial, 1, 0, 0))
        full, stripped = arms["baseline"], arms["no_certificates"]
        for row in (full, stripped):
            second = row.stopping.attempts[1]
            self.assertEqual((second.risks, second.cases), (4, 4))
        self.assertEqual(full.comparison.read_order, ("a", "x", "y"))
        self.assertEqual(full.response.result.status, "conflict")
        self.assertEqual(stripped.comparison.read_order, ("a", "x", "z"))
        self.assertEqual(stripped.response.result.status, "read_limit")
        self.assertFalse(stripped.response.result.answers)

    def test_same_original_can_be_reused_but_replacement_invalidates_the_table(self):
        plan = self.graph.plan(self.task, context=SCOPE, sources={k: k for k in "abc"},
                               origins={"c": "原件", "摘录": "原件"})
        for source, expected in (("摘录", "resolved"), ("另一份", "read_limit")):
            def read(_task, axis):
                return Observation("known", 0, source if axis.key == "c" else axis.key)

            row = self.graph.project(self.task, context=SCOPE, plan=plan, reader=read,
                                     adaptive=True, stopping=self.policy)
            self.assertEqual(row.response.result.status, expected)
            second = row.stopping.attempts[1]
            if source == "摘录":
                self.assertEqual(second.reused, 4)
                self.assertEqual(row.response.evidence[-1]["source"], source)
            else:
                self.assertEqual((second.status, second.reused), ("case_limit", 0))
                self.assertEqual(row.comparison.replans[-1].changed_sources, ("c",))

    def test_typed_values_unavailable_and_outside_are_distinct(self):
        for domain, actual, decode in (
            ((1, True), 1, lambda x: int(type(x["c"]) is bool)),
            ((0.0, -0.0), 0.0, lambda x: int(copysign(1, x["c"]) < 0)),
            ((None, 1), None, lambda x: x["c"]),
        ):
            graph = graph_for(self.anchor, self.unrelated, binding("c", ("c",), decode))
            policy = replace(self.policy, domains=dict(self.policy.domains, c=domain))
            row = run(graph, self.task, dict(self.values, c=actual), policy)
            self.assertTrue(row.stopping.stopped_early)
            self.assertEqual(row.stopping.attempts[-1].reused, 4)
            if actual is None:
                self.assertEqual(row.response.claims[0]["rule_refs"], ["anchor@1"])
                self.assertEqual(row.response.evidence[-1]["status"], "unknown")
        graph = graph_for(self.anchor, self.unrelated, binding("c", ("c",), lambda x: int(x["c"] == 1)))
        outside = run(graph, self.task, dict(self.values, c=2), self.policy)
        self.assertEqual(outside.stopping.attempts[-1].status, "outside_domain")
        self.assertEqual(outside.stopping.attempts[-1].reused, 0)
        self.assertEqual(outside.response.result.status, "read_limit")

    def test_no_cross_projection_or_cross_revision_hits(self):
        row = run(self.graph, self.task, self.values, self.policy)
        repeat = run(self.graph, self.task, self.values, self.policy)
        self.assertEqual(repeat.stopping.attempts[0].evaluated, 8)
        row.check(Behavior(row.response.projection_id, "goal", "外部验算", 1, "独立复测"))
        current = self.graph.versions("c")[-1].edge
        row.correct(replace(current, confidence=0.75))
        revised = run(self.graph, self.task, self.values, self.policy)
        self.assertEqual(revised.stopping.attempts[0].evaluated, 8)
        self.assertIn("c@2", revised.response.claims[0]["rule_refs"])
        self.assertNotIn("c@1", revised.response.claims[0]["rule_refs"])
        self.assertEqual(self.graph.version, 2)

    def test_reuse_never_promotes_an_unverified_rule_or_a_partial_table(self):
        with self.assertRaises(TypeError):
            replace(self.policy, reuse_cases=1)
        impure = graph_for(self.anchor, self.unrelated, binding("c", ("c",), lambda x: 0, pure=False))
        denied = run(impure, self.task, self.values, self.policy)
        self.assertEqual(denied.stopping.attempts[0].status, "unapproved_replay")
        self.assertTrue(all(a.reused == 0 for a in denied.stopping.attempts))
        limited = run(self.graph, self.task, self.values, replace(self.policy, max_cases=7))
        self.assertEqual(limited.stopping.attempts[0].status, "case_limit")
        self.assertFalse(limited.stopping.stopped_early)
        self.assertEqual(limited.response.result.status, "read_limit")
