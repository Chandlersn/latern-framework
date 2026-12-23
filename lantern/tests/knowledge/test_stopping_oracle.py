"""Exhaustive two-route stopping checks with isolated, synthetic review receipts."""

from collections import Counter
from dataclasses import replace
from itertools import product
import unittest

from lantern import Axis, Limits, Principle, ProjectionRequest, Rule
from lantern.framework import Observation
from lantern.framework.knowledge import Binding, CLISGraph, Concept, Confirmation, Edge, StopPolicy


BITS = (0, 1)
TABLES = tuple(product((*BITS, None), repeat=2))  # None denotes an inapplicable input.
CONTEXT = "两条合成二值记录"


def _binding(key, table):
    principle = Principle(key, "测试", f"对应表 {table}", "该项有定义",
                          "读数对应表中值", "另一条记录给出相反值", CONTEXT)
    rule = Rule("read_" + key, (key,), "truth", "对应的值是什么？", principle,
                lambda x: table[x[key]], lambda x, y: table[x[key]] == y,
                applies=lambda x: table[x[key]] is not None)
    return Binding(CONTEXT, "映射", rule, pure=True)


def _graph(left, right):
    graph = CLISGraph(bindings=(_binding("a", left), _binding("b", right)),
                      review=lambda change: Confirmation("test-only", change.digest))
    nodes = tuple(Concept(k, k, "合成二值字段", CONTEXT, 1) for k in ("a", "b", "truth"))
    edges = tuple(Edge("map_" + k, k, "truth", "映射", "按表取值", CONTEXT,
                       "检查输入", "同一编码的记录", "表项无定义", "比较两条记录",
                       CONTEXT, 1, rule="read_" + k) for k in ("a", "b"))
    graph.add(nodes=nodes, edges=edges)
    return graph


def _verdict(first, second):
    values = {first, second} - {None}
    if not values:
        return "no_candidate", {}
    if len(values) > 1:
        return "conflict", {}
    return "resolved", {"truth": next(iter(values))}


class StoppingOracleTests(unittest.TestCase):
    def test_reference_retains_required_readings_before_checking_an_intermediate(self):
        # All successful rules return 1. Reading m=0 first makes x -> m a
        # counterexample before u goes missing. Without the required prefix,
        # reading u first disables that competing route and hides the conflict.
        self._check_intermediate({"a": 1, "m": 0, "z": 1, "x": 1, "u": None},
                                 (1, 1, 5, 2, 3), required=("m", "z"), paired=("z", "x"))

    def test_first_source_change_makes_the_competing_intermediate_reachable(self):
        # a actually shares the original of m, not x. The new preference
        # selects x before the missing u, exposing the contradiction at m.
        trial = self._check_intermediate(
            {"a": 1, "m": 0, "x": 1, "u": None}, (1, 1, 3, 2), required=("m",), paired=("x",),
            sources={"a": "log", "x": "log", "m": "other", "u": "other"},
        )
        first = trial.comparison.replans[0]
        self.assertEqual((first.after_cycle, first.plan.selected.axes), (1, ("x",)))

    def _check_intermediate(self, readings, costs, *, required, paired, sources=None):
        axes = tuple(Axis(k, k, cost) for k, cost in zip(readings, costs))
        task = ProjectionRequest(CONTEXT, ("truth",), axes=axes)
        policy = StopPolicy(domains={k: (v,) for k, v in readings.items()},
                            basis="单值域与实际读数一致", required=required)
        bindings, edges = [], []
        for key, inputs, output in (("direct", ("a",), "truth"), ("via", ("u", "m"), "truth"),
                                    ("paired", paired, "truth"), ("derived", ("x",), "m")):
            principle = Principle(key, "测试", "恒为 1", "输入齐全", "结果为 1", "读数为 0", CONTEXT)
            rule = Rule(key, inputs, output, "结果是什么？", principle,
                        lambda x: 1, lambda x, y: y == 1)
            bindings.append(Binding(CONTEXT, "映射", rule, pure=True))
            edges.append(Edge("map_" + key, inputs[0], output, "映射", "恒为 1", CONTEXT,
                              "核对读数", "同一条件", "缺少输入", "独立核查", CONTEXT, 1, rule=key))
        graph = CLISGraph(bindings=bindings, review=lambda change: Confirmation("test-only", change.digest))
        graph.add(nodes=tuple(Concept(k, k, "测试字段", CONTEXT, 1) for k in (*readings, "truth")),
                  edges=edges)

        def read(_task, axis):
            value = readings[axis.key]
            source = "log" if axis.key == "x" else "other"
            return Observation("unknown") if value is None else Observation("known", value, source)

        def project(mode, next_question="paths"):
            request = replace(task, limits=Limits(review=mode))
            plan = None if sources is None else graph.plan(request, context=CONTEXT, sources=sources)
            return graph.project(request, context=CONTEXT, reader=read,
                                 stopping=replace(policy, next_question=next_question),
                                 plan=plan, adaptive=plan is not None)

        full = project("all").response.result
        self.assertEqual((full.status, full.conflict, full.answers), ("conflict", ("m",), {}))
        trial = project("available")
        result = trial.response.result
        self.assertFalse(trial.stopping.stopped_early)
        self.assertEqual((result.status, result.conflict, result.answers),
                         (full.status, full.conflict, full.answers))
        self.assertIn("x", [k for cycle in result.cycles for k in cycle.observed])
        for mode in ("cost", "contrast", "budget"):
            protected = project("available", mode)
            actual = protected.response.result
            self.assertEqual((actual.status, actual.conflict), ("conflict", ("m",)))
            self.assertTrue(protected.stopping.attempts)
            self.assertTrue(all(a.question is None for a in protected.stopping.attempts))
        return trial

    def test_all_partial_boolean_tables_and_input_pairs(self):
        policy = StopPolicy(domains={"a": BITS, "b": BITS}, basis="人工声明的有限域")
        task = ProjectionRequest(CONTEXT, ("truth",), axes=(Axis("a", "甲", 1), Axis("b", "乙", 2)),
                                 limits=Limits(review="available"))
        full_task = replace(task, limits=Limits(review="all"))
        counts = Counter()
        skipped = missed_conflicts = saved = 0
        for left, right in product(TABLES, repeat=2):
            graph = _graph(left, right)
            for a, b in product(BITS, repeat=2):
                case = (left, right, a, b)
                # The decision to stop can use a, never the actual value of b.
                can_stop = left[a] is not None and all(
                    _verdict(left[a], right[other]) == ("resolved", {"truth": left[a]})
                    for other in BITS
                )
                calls = []

                def read(_task, axis):
                    calls.append(axis.key)
                    value = a if axis.key == "a" else b
                    return Observation("known", value, axis.key, str(value))

                full = graph.project(full_task, context=CONTEXT, reader=read).response.result
                self.assertEqual((full.status, full.answers), _verdict(left[a], right[b]), case)
                self.assertEqual((calls, full.spent), (["a", "b"], 3), case)
                calls.clear()
                trial = graph.project(task, context=CONTEXT, reader=read, stopping=policy)
                result = trial.response.result
                counts[full.status] += 1
                missed_conflicts += full.status == "conflict" and result.status != "conflict"
                skipped += "b" not in calls
                saved += full.spent - result.spent
                self.assertEqual((result.status, result.answers), (full.status, full.answers), case)
                self.assertEqual(calls, ["a"] if can_stop else ["a", "b"], case)
                self.assertEqual(result.spent, 1 if can_stop else 3, case)
        self.assertEqual(counts, {"resolved": 216, "conflict": 72, "no_candidate": 36})
        self.assertEqual((sum(counts.values()), missed_conflicts, skipped, saved), (324, 0, 96, 192))
