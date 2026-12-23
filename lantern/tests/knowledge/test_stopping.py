"""Synthetic, reviewed-for-tests-only CLIS graphs. No external sources or model calls."""

from dataclasses import replace
from itertools import product
from math import copysign
from unittest import TestCase
from unittest.mock import Mock

from lantern import Axis, AxisQualityStore, AxisSpec, Limits, Principle, ProjectionRequest, Rule
from lantern.examples import clis_selection as demo
from lantern.framework import Observation
from lantern.framework.knowledge import Behavior, Binding, CLISGraph, Concept, Confirmation, Edge, StopPolicy


SCOPE = "有限状态对照"
BINARY = (0, 1)


def _rule(key, start, end, operation, *, pure=True, applies=lambda _: True):
    principle = Principle(key, "测试", "合成编码", "相同事件", "编码相同", "读数冲突", SCOPE)
    rule = Rule(key, (start,), end, "编码对应什么值", principle, lambda x: operation(x[start]),
                lambda x, y: True, applies=applies)
    return Binding(SCOPE, "映射", rule, pure=pure)


def _graph(*bindings):
    graph = CLISGraph(bindings=bindings, review=lambda sheet: Confirmation("test-only", sheet.digest))
    edges = tuple(Edge(b.rule.key, b.rule.inputs[0], b.rule.output, b.kind, "编码转换", b.context,
                       "按表读取", "同类对照", "规则变化", "对照原始记录", SCOPE, 1, rule=b.rule.key)
                  for b in bindings)
    keys = {k for edge in edges for k in (edge.start, edge.end)}
    graph.add(nodes=tuple(Concept(k, k, "字段", SCOPE, 1) for k in sorted(keys)), edges=edges)
    return graph


def _read(values, calls):
    def reader(task, axis):
        calls.append(axis.key)
        value = values[axis.key]
        return Observation("unknown") if value is None else Observation("known", value, axis.key)
    return reader


class StoppingTests(TestCase):
    def setUp(self):
        self.first = _rule("left", "a", "goal", int)
        self.second = _rule("right", "b", "goal", lambda x: 1)
        self.graph = _graph(self.first, self.second)
        self.request = ProjectionRequest("样例", ("goal",), axes=(Axis("a", "a"), Axis("b", "b", 2)),
                                         limits=Limits(review="available"), invocation_id="same-id")
        self.policy = StopPolicy({"a": BINARY, "b": BINARY}, basis="合成二值约定")
        self.calls = []

    def run_case(self, *, values=None, graph=None, policy=None, request=None):
        self.calls.clear()
        return (graph or self.graph).project(
            request or self.request, context=SCOPE, stopping=policy or self.policy,
            reader=_read(values or {"a": 1, "b": 0}, self.calls))

    def test_only_actual_observations_can_support_a_claim(self):
        trial = self.run_case()
        self.assertEqual(self.calls, ["a"])
        self.assertTrue(trial.stopping.stopped_early)
        attempt, = trial.stopping.attempts
        self.assertEqual((attempt.status, attempt.cases, attempt.evaluated), ("stable", 2, 2))
        self.assertTrue(attempt.possible_support)
        self.assertEqual(trial.response.claims[0]["rule_refs"], ["left@1"])
        self.assertEqual(len(trial.response.claims[0]["evidence_refs"]), 1)
        self.assertEqual(trial.response.result.spent, 1)
        assessment = trial.check(Behavior(trial.response.projection_id, "goal", "外部检验", 1, "独立复测"))
        self.assertEqual(assessment.stopping, trial.stopping)
        self.assertEqual(assessment.paths, (("left@1",),))
        self.assertTrue(self.graph.history[0].change.pure_rules)
        self.assertEqual(self.graph.version, 1)
        self.assertEqual(self.graph.preview(edges=(replace(self.graph.edges()[0].edge, key="check"),))
                         .pure_rules, ("left",))

    def test_local_completions_do_not_call_the_host_model(self):
        calls = []

        def model(payload):
            calls.append(payload["operation"])
            if payload["operation"] == "observe":
                return {"axis": "a", "status": "known", "source": "日志",
                        "quote": "甲栏记为1。", "value": "1"}
            self.assertEqual([c["rule"] for c in payload["candidates"]], ["left@1"])
            return {"proposals": [{"rule": "left@1", "question": "核对甲栏",
                                   "prediction": "读数相同", "refutation": "读数不同"}]}

        task = replace(self.request, documents={"日志": "甲栏记为1。"})
        policy = replace(self.policy, domains={"a": ("0", "1"), "b": BINARY})
        trial = self.graph.project(task, context=SCOPE, model=model, stopping=policy)
        self.assertTrue(trial.stopping.stopped_early)
        self.assertEqual(trial.stopping.attempts[0].evaluated, 2)
        self.assertEqual(calls, ["observe", "propose"])
        self.assertEqual(trial.response.result.answers, {"goal": 1})

    def test_no_extra_support_and_all_mode_still_reads_both(self):
        graph = _graph(self.first, _rule("right", "b", "goal", int, applies=lambda _: False))
        trial = self.run_case(graph=graph)
        self.assertTrue(trial.stopping.stopped_early)
        self.assertFalse(trial.stopping.attempts[0].possible_support)
        full = self.run_case(graph=graph, request=replace(self.request, limits=Limits(review="all")))
        self.assertFalse(full.stopping.stopped_early)
        self.assertFalse(full.stopping.attempts)
        self.assertEqual(self.calls, ["a", "b"])

    def test_counterexample_is_not_actual_evidence(self):
        graph = _graph(self.first, _rule("right", "b", "goal", int))
        trial = self.run_case(graph=graph, values={"a": 1, "b": 1})
        attempt, = trial.stopping.attempts
        self.assertEqual(attempt.status, "counterexample")
        self.assertEqual(attempt.hypothetical, {"b": 0})
        self.assertEqual(attempt.conflict, ("goal",))
        self.assertFalse(trial.stopping.stopped_early)
        self.assertEqual(self.calls, ["a", "b"])
        self.assertEqual(trial.response.result.answers, {"goal": 1})
        self.assertEqual(trial.response.result.status, "resolved")
        self.assertEqual(len(trial.response.claims[0]["evidence_refs"]), 2)

    def test_all_goals_must_survive_the_same_completion(self):
        graph = _graph(self.first, self.second, _rule("third", "a", "other", int),
                       _rule("fourth", "b", "other", int))
        task = replace(self.request, goals=("goal", "other"))
        trial = self.run_case(graph=graph, request=task)
        self.assertEqual(self.calls, ["a", "b"])
        self.assertEqual(trial.stopping.attempts[0].conflict, ("other",))
        self.assertEqual(trial.response.result.status, "conflict")
        self.assertFalse(trial.response.result.answers)

    def test_hidden_intermediate_conflict_despite_constant_endpoint(self):
        graph = _graph(_rule("left", "a", "m", int), _rule("right", "b", "m", int),
                       _rule("constant", "m", "goal", lambda _: 1))
        trial = self.run_case(graph=graph)
        self.assertEqual(self.calls, ["a", "b"])
        self.assertEqual(trial.response.result.status, "conflict")
        self.assertEqual(trial.response.result.conflict, ("m",))
        self.assertEqual(trial.stopping.attempts[0].conflict, ("m",))
        self.assertFalse(trial.response.result.answers)

    def test_signed_zero_conflict_must_survive_both_read_orders(self):
        graph = _graph(_rule("left", "a", "m", float), _rule("right", "b", "m", float),
                       _rule("sign", "m", "goal", lambda v: copysign(1.0, v)))
        policy = StopPolicy({k: (0.0, -0.0) for k in "ab"}, SCOPE, next_question="budget")
        for costs, review in product(((1, 2), (2, 1)), ("all", "available")):
            axes = tuple(replace(axis, cost=c) for axis, c in zip(self.request.axes, costs))
            task = replace(self.request, axes=axes, limits=Limits(review=review))
            trial = self.run_case(values={"a": 0.0, "b": -0.0}, graph=graph, policy=policy, request=task)
            result = trial.response.result
            self.assertEqual((result.status, result.conflict, result.answers), ("conflict", ("m",), {}))

    def test_no_decisive_answer_if_a_counterexample_cannot_be_checked(self):
        graph = _graph(self.first, _rule("right", "b", "goal", int))
        trial = self.run_case(graph=graph, request=replace(
            self.request, limits=Limits(review="available", read_budget=1)))
        self.assertEqual(trial.response.result.status, "read_limit")
        self.assertEqual(trial.response.result.needs, ("b",))
        self.assertFalse(trial.response.result.answers)
        self.assertEqual(self.calls, ["a"])

    def test_unapproved_hypothetical_code_is_never_run(self):
        forbidden = Mock(side_effect=AssertionError("unexpected hypothetical evaluation"))
        graph = _graph(self.first, _rule("right", "b", "goal", forbidden, pure=False))
        request = replace(self.request, limits=Limits(review="available", read_budget=1))
        trial = self.run_case(graph=graph, request=request)
        self.assertEqual(trial.stopping.attempts[0].status, "unapproved_replay")
        self.assertEqual(trial.response.result.status, "read_limit")
        self.assertEqual(graph.history[0].change.pure_rules, ("left",))
        forbidden.assert_not_called()

    def test_missing_domain_outside_value_case_limit_and_reference_failure(self):
        for domains, maximum, expected in (({}, 5, "missing_domain"),
                                           ({"a": (True,), "b": BINARY}, 5, "outside_domain"),
                                           (self.policy.domains, 1, "case_limit")):
            trial = self.run_case(policy=StopPolicy(domains, "有限约束", max_cases=maximum))
            self.assertEqual(trial.stopping.attempts[0].status, expected)
            self.assertEqual(self.calls, ["a", "b"])
            self.assertFalse(trial.stopping.stopped_early)
        graph = _graph(self.first, _rule("right", "b", "goal", lambda v: 1 // (1-v)))
        trial = self.run_case(graph=graph)
        self.assertEqual(trial.stopping.attempts[0].status, "reference_error")
        self.assertEqual(trial.response.result.status, "resolved")
        self.assertEqual(self.calls, ["a", "b"])

    def test_required_observation_cannot_be_replaced_by_a_derived_value(self):
        graph = _graph(_rule("derived", "a", "b", int), _rule("map", "b", "goal", int))
        policy = replace(self.policy, required=("b",))
        missing = self.run_case(graph=graph, policy=policy, values={"a": 1, "b": None})
        self.assertEqual(missing.stopping.unmet, ("b",))
        self.assertEqual(missing.response.result.status, "needs_evidence")
        self.assertFalse(missing.response.result.answers)
        limited = self.run_case(policy=policy, request=replace(
            self.request, limits=Limits(review="available", read_budget=1)))
        self.assertEqual(limited.stopping.unmet, ("b",))
        self.assertEqual(limited.response.result.status, "read_limit")
        self.assertFalse(limited.response.result.answers)
        checked = self.run_case(policy=policy)
        self.assertEqual(self.calls[0], "b")
        self.assertEqual(self.calls.count("b"), 1)
        self.assertFalse(checked.stopping.unmet)
        self.assertEqual(checked.response.result.spent, 3)
        store = AxisQualityStore().register(AxisSpec(self.request.axes[1]), status="retired")
        with self.assertRaisesRegex(ValueError, "eligible"):
            self.run_case(policy=policy, request=replace(self.request, quality_store=store))
        self.assertEqual(self.calls, [])

    def test_prior_unknown_must_fit_the_declared_domain(self):
        graph = _graph(self.first, self.second, _rule("third", "c", "goal", lambda _: 1))
        task = replace(self.request, axes=(*self.request.axes, Axis("c", "c", 3)))
        for domain, expected, calls in (((0,), "outside_domain", ["a", "b", "c"]),
                                        ((None, 0), "stable", ["a", "b"])):
            policy = StopPolicy({"a": domain, "b": BINARY, "c": BINARY}, "缺失约定")
            trial = self.run_case(graph=graph, request=task, policy=policy, values={"a": None, "b": 1, "c": 0})
            self.assertEqual(trial.stopping.attempts[0].status, expected)
            self.assertEqual(self.calls, calls)

    def test_policy_validation_and_scope(self):
        for bad in ({"a": ()}, {"a": (1, 1)}, {"a": (float("nan"),)}, {"b": "01"}):
            with self.assertRaises(ValueError):
                StopPolicy(bad, "约定")
        with self.assertRaises(ValueError):
            self.run_case(policy=replace(self.policy, domains={"retired": BINARY}))
        with self.assertRaises(TypeError):
            self.run_case(policy=self.policy.to_dict())
        with self.assertRaises(ValueError):
            self.run_case(policy=replace(self.policy, required=("a", "a")))
        first = self.run_case()
        other = self.run_case(policy=replace(self.policy, basis="另一版取值约定"))
        self.assertNotEqual(first.response.projection_id, other.response.projection_id)

    def test_matched_replanning_conflicts_and_pending_checks(self):
        graph = CLISGraph(bindings=demo.bindings(),
                          review=lambda sheet: Confirmation("test", sheet.digest))
        nodes, edges = demo.drafts()
        graph.add(nodes=nodes, edges=edges)
        original = demo.request()
        axes = tuple(replace(a, cost=c) for a, c in zip(original.axes, (2, 3, 1)))
        policy = StopPolicy({"a": ("I", "O"), "b": ("开", "关"), "c": (None, "?", "I", "O")}, "编码约定")
        flips = hidden = blocked = conflicts = 0
        for a, b, c, budget in product(("O", "I"), ("关", "开"), (None, "?"), (4, 6)):
            task = replace(original, axes=axes, limits=Limits(review="available", read_budget=budget))
            plan = graph.plan(task, context=demo.SCOPE, sources=demo.SOURCES, origins=demo.ORIGINS)

            def read(task, axis):
                value = {"a": a, "b": b, "c": c}[axis.key]
                return Observation("unknown") if value is None else Observation("known", value, demo.SOURCES[axis.key])

            def run(adaptive, stopping):
                return graph.project(task, context=demo.SCOPE, plan=plan, adaptive=adaptive,
                                     reader=read, stopping=stopping)

            plain = [run(v, None) for v in (False, True)]
            flips += plain[0].response.result.answers != plain[1].response.result.answers
            guarded = [run(v, policy) for v in (False, True)]
            left, right = (trial.response.result for trial in guarded)
            hidden += left.answers != right.answers
            self.assertEqual(left.status, right.status)
            self.assertTrue(all(not t.stopping.stopped_early for t in guarded))
            if budget == 4:
                self.assertEqual(left.status, "read_limit")
                self.assertFalse(left.answers or right.answers)
                self.assertTrue(all(t.comparison.pending_checks for t in guarded))
                blocked += 1
            else:
                self.assertEqual((left.spent, right.spent), (6, 6))
                self.assertEqual(left.status, "resolved" if (a == "I") == (b == "开") else "conflict")
                conflicts += left.status == "conflict"
        self.assertEqual((flips, hidden, blocked, conflicts), (8, 0, 8, 4))
