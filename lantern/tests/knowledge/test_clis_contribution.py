"""Matched projections isolate the contribution of reviewed CLIS metadata."""

from collections import Counter
from dataclasses import replace
from itertools import product
import unittest

from lantern import Axis, Limits, Principle, ProjectionPlugin, ProjectionRequest, Rule
from lantern.framework import Observation
from lantern.framework.knowledge import QUESTIONS, Behavior, Binding, CLISGraph, Concept, Confirmation, Edge


SCOPE = "合成二值编码"


def _rule(key, inputs, output, derive, context=SCOPE):
    # Give both hosts identical IDs before either host runs. In particular,
    # the ordinary plugin never obtains its rules or sort order from CLIS.
    principle = Principle(key, "测试", "按编码表解读", context, "两路一致", "两路不一致", SCOPE)
    return Rule(key + "@1", inputs, output, "编码是什么？", principle,
                derive, lambda x, y: y == derive(x))


def _graph(entries):
    bindings = [Binding(context, kind, rule) for context, kind, rule in entries]
    graph = CLISGraph(bindings=bindings, review=lambda c: Confirmation("test-only", c.digest))
    edges = tuple(Edge(rule.key.removesuffix("@1"), rule.inputs[0], rule.output, kind,
                       "核对编码", context, "查原始读数", "同类记录", "编码失效",
                       "独立测量", SCOPE, 1, rule=rule.key) for context, kind, rule in entries)
    nodes = {k for edge in edges for k in (edge.start, edge.end)}
    graph.add(nodes=tuple(Concept(k, k, "合成字段", SCOPE, 1) for k in sorted(nodes)), edges=edges)
    return graph


def _trace(result):
    # Projection IDs contain domain versions, which intentionally differ.
    # Keep the actual readings, supplied facts, sources and proof routes.
    observed = tuple(tuple(cycle.observed.items()) for cycle in result.cycles)
    return result.status, result.answers, result.conflict, observed, result.spent, result.audit


class CLISContributionTests(unittest.TestCase):
    def compare(self, graph, context, rules, request, readings):
        calls = []

        def read(_task, axis):
            key = axis.key
            calls.append(key)
            if readings[key] is None:
                return Observation("unknown")
            return Observation("known", readings[key], key, request.documents[key])

        plugin = ProjectionPlugin()
        plain = plugin.project(replace(request, rules=rules), reader=read)
        plain_calls = tuple(calls)
        calls.clear()
        trial = graph.project(request, context=context, plugin=plugin, reader=read,
                              plan=None, stopping=None, adaptive=False)
        case = context, readings, request.facts, request.limits
        self.assertEqual(tuple(calls), plain_calls, case)
        self.assertEqual(_trace(trial.response.result), _trace(plain.result), case)
        return trial

    def test_same_rules_facts_and_readings_without_optional_policies(self):
        # Both paths cost 2. The second uses an intermediate and two fields.
        rules = (
            _rule("direct", ("a",), "goal", lambda x: x["a"]),
            _rule("decode", ("b",), "signal", lambda x: x["b"]),
            _rule("combine", ("c", "signal"), "goal", lambda x: x["c"] ^ x["signal"]),
        )
        graph = _graph(tuple((SCOPE, "映射", rule) for rule in rules))
        axes = (Axis("a", "甲", 2), Axis("b", "乙"), Axis("c", "丙"))
        first = ((None, {}), (0, {}), (1, {}), (0, {"a": 0}), (1, {"a": 1}))
        counts = Counter()
        spent = 0
        for (a, facts), b, c, mode, budget in product(
                first, (None, 0, 1), (None, 0, 1), ("all", "available"), (2, 3, 4)):
            readings = {"a": a, "b": b, "c": c}
            docs = {k: f"{k}={v}" for k, v in readings.items() if v is not None}
            request = ProjectionRequest(SCOPE, ("goal",), axes=axes, facts=facts, documents=docs,
                                        limits=Limits(review=mode, read_budget=budget))
            trial = self.compare(graph, SCOPE, rules, request, readings)
            counts[trial.response.result.status] += 1
            spent += trial.response.result.spent
        self.assertEqual(counts, {"resolved": 156, "conflict": 8, "needs_evidence": 16, "read_limit": 90})
        self.assertEqual(spent, 684)

    def test_relation_kind_changes_the_review_question_with_the_same_computation(self):
        rule = _rule("direct", ("a",), "goal", lambda x: x["a"])
        request = ProjectionRequest(SCOPE, ("goal",), axes=(Axis("a", "甲"),), documents={"a": "a=0"})
        traces, actions = [], []
        for kind in ("映射", "推演"):
            graph = _graph(((SCOPE, kind, rule),))
            trial = self.compare(graph, SCOPE, (rule,), request, {"a": 0})
            traces.append(_trace(trial.response.result))
            outcome = Behavior(trial.response.projection_id, "goal", "复测", 1, "独立复测单")
            report = trial.check(outcome)
            self.assertEqual((report.verdict, report.predicted, report.used),
                             ("counterexample", 0, ("direct@1",)))
            action = report.inspections[0].action
            self.assertIn(QUESTIONS[kind], action)
            actions.append(action)
        self.assertEqual(traces[0], traces[1])
        self.assertNotEqual(actions[0], actions[1])

    def test_context_filter_matches_manual_selection_for_both_encodings(self):
        by_context = {
            "正码": (_rule("positive", ("a",), "goal", lambda x: x["a"], "正码"),),
            "反码": (_rule("negative", ("a",), "goal", lambda x: 1 - x["a"], "反码"),),
        }
        graph = _graph(tuple((context, "映射", rules[0]) for context, rules in by_context.items()))
        for context, value in product(by_context, (0, 1)):
            request = ProjectionRequest(SCOPE, ("goal",), axes=(Axis("a", "甲"),),
                                        documents={"a": f"a={value}"})
            trial = self.compare(graph, context, by_context[context], request, {"a": value})
            result = trial.response.result
            self.assertEqual(result.status, "resolved")
            self.assertEqual(result.answers, {"goal": value if context == "正码" else 1 - value})
            self.assertEqual(trial.response.claims[0]["rule_refs"], [by_context[context][0].key])
