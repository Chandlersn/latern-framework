"""Run the real projection engine on synthetic observations, with isolated test receipts."""

from dataclasses import replace
from itertools import product
import json
import unittest
from unittest.mock import Mock

from lantern import AxisQualityStore, AxisSpec, Limits, Rule
from lantern.examples import clis_selection as demo
from lantern.framework import Observation
from lantern.framework.knowledge import Behavior, Binding, CLISGraph, Confirmation


class AdaptiveProjectionTests(unittest.TestCase):
    def setUp(self):
        self.graph = CLISGraph(bindings=demo.bindings(),
                               review=lambda change: Confirmation("test-only", change.digest))
        nodes, edges = demo.drafts()
        self.graph.add(nodes=nodes, edges=edges)
        request = demo.request()
        axes = tuple(replace(a, cost=c) for a, c in zip(request.axes, (2, 3, 1)))
        self.request = replace(request, axes=axes, invocation_id="same-call",
                               limits=Limits(read_budget=4, review="available"))

    def plan(self, request):
        sources = {k: s for k, s in demo.SOURCES.items() if k not in request.facts}
        return self.graph.plan(request, context=demo.SCOPE, sources=sources, origins=demo.ORIGINS)

    def project(self, reader, *, request=None, adaptive=True, plan=None):
        request = request or self.request
        return self.graph.project(request, context=demo.SCOPE, reader=reader,
                                  plan=plan or self.plan(request), adaptive=adaptive)

    @staticmethod
    def missing_c(task, axis):
        return Observation("unknown") if axis.key == "c" else demo.observe(task, axis)

    def test_failure_changes_the_next_read_without_restarting(self):
        plan = self.plan(self.request)
        original = plan.to_dict()
        initial = self.graph.digest
        reader = Mock(wraps=self.missing_c)
        trial = self.project(reader, plan=plan)
        fixed = self.project(self.missing_c, plan=plan, adaptive=False)
        self.assertEqual([c.args[1].key for c in reader.call_args_list], ["c", "a"])
        self.assertEqual(fixed.comparison.read_order, ("c", "b"))
        self.assertEqual((trial.comparison.spent, fixed.comparison.spent), (3, 4))
        self.assertEqual(trial.response.result.answers, fixed.response.result.answers)
        self.assertEqual(trial.response.result.answers, {"truth": 1})
        self.assertNotEqual(trial.response.projection_id, fixed.response.projection_id)
        self.assertFalse(fixed.comparison.replans)
        self.assertNotIn("replans", fixed.comparison.to_dict())
        step, = trial.comparison.replans
        self.assertEqual((step.after_cycle, step.spent, step.remaining), (1, 1, 3))
        self.assertEqual((step.unavailable, step.known, step.blocked), (("c",), (), ()))
        self.assertEqual(step.plan.selected.axes, ("a",))
        self.assertEqual(step.plan.selected.cost, 2)
        self.assertEqual(step.plan.full.losses[0].key, "值班日志")
        self.assertIn("值班日志", [w.key for w in trial.comparison.new_losses])
        self.assertEqual(trial.response.claims[0]["rule_refs"], ["a_map@1"])
        self.assertEqual(self.graph.digest, initial)
        self.assertEqual(plan.to_dict(), original)
        self.assertEqual(self.project(demo.observe, plan=plan).comparison.replans, ())
        self.assertNotIn("日志甲栏记为", json.dumps(trial.comparison.to_dict(), ensure_ascii=False))

    def test_failed_rule_does_not_remove_other_uses_of_its_principle(self):
        def read(task, axis):
            obs = demo.observe(task, axis)
            return replace(obs, value="?", quote="无法解码") if axis.key == "c" else obs

        trial = self.project(read)
        step, = trial.comparison.replans
        self.assertEqual(step.blocked, ("c_map@1",))
        self.assertEqual(step.unavailable, ())
        self.assertEqual(step.known, ("c",))
        self.assertEqual(trial.comparison.read_order, ("c", "a"))
        self.assertEqual(trial.response.result.answers, {"truth": 1})
        self.assertEqual(trial.response.result.cycles[0].reviews[0].status, "inapplicable")
        self.assertEqual(self.project(read, adaptive=False).comparison.read_order, ("c", "b"))

    def test_shared_input_is_retained_and_only_charged_once_after_failure(self):
        # Both routes require c. Missing a leaves c+b, with exactly the
        # cost of b still available. c must remain in the evidence chain.
        def joint(key):
            rule = Rule("join_" + key, ("c", key), "truth", "对照两个字段", demo.bindings()[0].rule.principle,
                        lambda x: int(x["c"] == "I" and x[key] in ("开", "I")),
                        lambda x, y: y == 1)
            return Binding(demo.SCOPE, "映射", rule)

        nodes, edges = demo.drafts()
        graph = CLISGraph(bindings=(joint("a"), joint("b")),
                          review=lambda change: Confirmation("test-only", change.digest))
        graph.add(nodes=nodes, edges=(replace(edges[0], rule="join_a"), replace(edges[1], rule="join_b"),
                                      replace(edges[2], rule=None)))
        request = replace(self.request, limits=Limits(read_budget=6))
        plan = graph.plan(request, context=demo.SCOPE, sources=demo.SOURCES, origins=demo.ORIGINS)

        def read(task, axis):
            return Observation("unknown") if axis.key == "a" else demo.observe(task, axis)

        trial = graph.project(request, context=demo.SCOPE, plan=plan, adaptive=True, reader=read)
        step, = trial.comparison.replans
        self.assertEqual(trial.comparison.read_order, ("c", "a", "b"))
        self.assertEqual((step.known, step.spent, step.remaining), (("c",), 3, 3))
        self.assertEqual((step.plan.selected.axes, step.plan.selected.cost), (("b",), 3))
        self.assertIn(("observation", "c"), [(x.kind, x.key) for x in step.plan.selected.losses])
        self.assertEqual(trial.response.result.spent, 6)
        self.assertEqual(trial.response.result.status, "resolved")
        self.assertEqual(len(trial.response.claims[0]["evidence_refs"]), 2)

    def test_pending_alternative_and_schedule_follow_a_reviewed_correction(self):
        trial = self.project(self.missing_c)
        check, = trial.comparison.pending_checks
        self.assertEqual((check.goal, check.missing, check.edges), ("truth", ("b",), ("b_map@1",)))
        assessment = trial.check(Behavior(trial.response.projection_id, "truth", "独立核查", 0, "复测"))
        self.assertIn("补查 b", assessment.inspections[0].action)
        revision = trial.correct(replace(demo.drafts()[1][0], confidence=0.5))
        record = revision.to_dict()["change"]["feedback"]["comparison"]
        self.assertEqual(record["pending_checks"][0]["missing"], ["b"])
        self.assertEqual(record["replans"][0]["unavailable"], ["c"])
        self.assertEqual(record["replans"][0]["plan"]["selected"]["axes"], ["a"])

    def test_no_reader_does_not_offer_a_route_to_unavailable_inputs(self):
        task = replace(self.request, facts={"c": "?"})
        trial = self.project(None, request=task)
        step, = trial.comparison.replans
        self.assertEqual((step.unavailable, step.blocked), (("a", "b"), ("c_map@1",)))
        self.assertEqual(step.plan.status, "unreachable")
        self.assertFalse(trial.response.result.answers)

    def test_removing_unknown_origin_restores_source_comparisons(self):
        plan = self.graph.plan(self.request, context=demo.SCOPE, sources={"a": "same", "b": "same"})
        self.assertEqual(plan.unmapped, ("c",))
        trial = self.project(self.missing_c, plan=plan)
        step, actual = trial.comparison.replans
        self.assertFalse(step.plan.unmapped)
        self.assertEqual([(w.kind, w.key) for w in step.plan.full.losses], [("source", "same")])
        self.assertEqual(actual.changed_sources, ("a",))
        self.assertEqual((actual.known, actual.remaining), (("a",), 1))
        self.assertFalse(actual.plan.full.losses)
        self.assertEqual(actual.plan.selected.axes, ())

    def test_newly_shared_observation_origin_is_in_the_replan_and_check(self):
        def read(task, axis):
            obs = demo.observe(task, axis)
            return replace(obs, source="日志甲栏") if axis.key == "c" else obs

        trial = self.project(read)
        step, = trial.comparison.replans
        self.assertEqual(step.changed_sources, ("c",))
        self.assertEqual(step.known, ("c",))
        self.assertEqual(step.plan.baseline.axes, ())
        self.assertEqual(step.plan.baseline.cost, 0)
        self.assertEqual(step.plan.selected.axes, ("b",))
        self.assertEqual(step.plan.selected.cost, 3)
        self.assertEqual([(w.kind, w.key) for w in step.plan.full.losses], [("source", "值班日志")])
        self.assertIn("c", [w.key for w in step.plan.baseline.losses])
        self.assertEqual(trial.comparison.unread, ("b",))
        evidence = Behavior(trial.response.projection_id, "truth", "核对", 1, "值班日志")
        with self.assertRaisesRegex(ValueError, "separate source"):
            trial.check(evidence)

    def test_one_unreachable_goal_does_not_discard_other_goals(self):
        task = replace(self.request, goals=("c", "truth"))
        trial = self.project(self.missing_c, request=task)
        step, = trial.comparison.replans
        self.assertEqual((step.plan.reachable, step.plan.unreachable), (("truth",), ("c",)))
        self.assertEqual(step.plan.selected.axes, ("a",))
        self.assertEqual(trial.response.result.status, "needs_evidence")
        self.assertEqual(trial.response.result.answers, {"truth": 1})
        self.assertEqual(trial.response.result.missing, ("c",))

    def test_no_routes_no_budget_and_no_reactivation(self):
        trial = self.project(lambda *_: Observation("unknown"),
                             request=replace(self.request, limits=Limits()))
        self.assertEqual(trial.comparison.spent, 6)
        self.assertEqual(len(trial.comparison.replans), 3)
        self.assertEqual(trial.comparison.replans[-1].plan.status, "unreachable")
        self.assertFalse(trial.response.result.answers)
        store = AxisQualityStore().register(AxisSpec(self.request.axes[0]), status="retired")
        limited = replace(self.request, quality_store=store, limits=Limits(read_budget=1))
        trial = self.project(self.missing_c, request=limited)
        step, = trial.comparison.replans
        self.assertEqual(step.remaining, 0)
        self.assertEqual(step.plan.status, "insufficient_budget")
        self.assertIsNone(step.plan.selected)
        self.assertEqual(step.plan.baseline.axes, ("b",))
        self.assertEqual(trial.comparison.read_order, ("c",))
        self.assertEqual(trial.response.result.status, "read_limit")

    def test_conflict_and_outside_are_terminal_even_with_an_affordable_detour(self):
        for status in ("conflict", "outside"):
            trial = self.project(lambda *_: Observation(status, source="记录"))
            self.assertEqual(trial.response.result.status, status)
            self.assertEqual(trial.comparison.read_order, ("c",))
            self.assertFalse(trial.comparison.replans)
        check = replace(self.request, limits=Limits(checks=0))
        trial = self.project(demo.observe, request=check)
        self.assertEqual(trial.response.result.status, "check_limit")
        self.assertFalse(trial.comparison.replans)

    def test_available_policy_cannot_discard_an_already_supplied_counterexample(self):
        task = replace(self.request, facts={"b": "关"}, limits=Limits(review="available"))
        trial = self.project(self.missing_c, request=task)
        self.assertEqual(trial.response.result.status, "conflict")
        self.assertFalse(trial.response.result.answers)

    def test_opt_in_needs_a_matching_plan_and_a_real_boolean(self):
        reader = Mock()
        with self.assertRaisesRegex(ValueError, "requires a CLIS plan"):
            self.graph.project(self.request, context=demo.SCOPE, reader=reader, adaptive=True)
        with self.assertRaises(TypeError):
            self.project(reader, adaptive="false")
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.project(reader, request=replace(self.request, revision="next"), plan=self.plan(self.request))
        reader.assert_not_called()

    def test_matched_runs_separate_cost_order_and_disagreement(self):
        # 2x2 possible remaining readings, two failure modes, two budgets,
        # two review policies. Both schedulers see identical material each time.
        pairs = flips = conflicts = incomplete = 0
        for a, b, c, budget, review in product(("O", "I"), ("关", "开"), (None, "?"),
                                               (4, 6), ("all", "available")):
            def read(task, axis):
                value = {"a": a, "b": b, "c": c}[axis.key]
                if value is None:
                    return Observation("unknown")
                return Observation("known", value, demo.SOURCES[axis.key], value)

            task = replace(self.request, limits=Limits(read_budget=budget, review=review))
            fixed, adaptive = (self.project(read, request=task, adaptive=v) for v in (False, True))
            left, right = fixed.response.result, adaptive.response.result
            self.assertLessEqual(max(left.spent, right.spent), budget)
            self.assertEqual(left.status, right.status)
            pairs += 1
            if review == "available":
                self.assertEqual((left.spent, right.spent), (4, 3))
                self.assertEqual((left.answers["truth"], right.answers["truth"]),
                                 (int(b == "开"), int(a == "I")))
                flips += left.answers != right.answers
            elif budget == 4:
                self.assertEqual(left.status, "read_limit")
                self.assertFalse(left.answers or right.answers)
                self.assertEqual((left.needs, right.needs), (("a",), ("b",)))
                incomplete += 1
            else:
                self.assertEqual((left.spent, right.spent), (6, 6))
                self.assertEqual(left.answers, right.answers)
                self.assertEqual(left.status, "resolved" if (a == "I") == (b == "开") else "conflict")
                conflicts += left.status == "conflict"
        self.assertEqual((pairs, flips, conflicts, incomplete), (32, 8, 4, 8))
