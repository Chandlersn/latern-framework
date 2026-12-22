"""Compare factored scheduling against independent global search and counterexamples."""

from fractions import Fraction
from itertools import product
from math import prod
import unittest

from lantern import Axis, Case, Lantern, Limits, ProjectionNetwork, ProjectionNode, Space, Task
from lantern.studies.composition_study import equality_network, output_comparison, replay, scaling
from lantern.framework import Observation
from lantern.studies.projection_study import DATASETS


def binary(key, inputs, mask):
    return ProjectionNode(key, tuple(inputs),
                          {x: str((mask >> i) & 1) for i, x in enumerate(product((0, 1), repeat=2))})


class LocalPlanTests(unittest.TestCase):
    def test_all_pairs_of_boolean_functions_match_global_weighted_search(self):
        axes = tuple(Axis(k, k, cost=n) for k, n in zip("abcd", (3, 1, 2, 1)))
        counts = {"a": (0, 2), "b": (3, 2), "c": (5, 1), "d": (1, 1)}
        costs = {a.key: a.cost for a in axes}
        for m, n in product(range(16), repeat=2):
            left, right = binary("L", "ac", m), binary("R", "bd", n)
            network = ProjectionNetwork.compile(axes, (left, right), outputs=("L", "R"))
            planned = network.plan_independent(counts)
            paid, cases = 0, []
            for x in product((0, 1), repeat=4):
                facts = dict(zip("abcd", x))
                weight = prod(1 + counts[k][v] for k, v in facts.items())
                target = {"L": left.rows[x[::2]], "R": right.rows[x[1::2]]}
                cases.append(Case({k: str(v) for k, v in facts.items()}, "".join(target.values()), weight))
                observed = {}
                while (key := planned.inspect(observed).next_axis) is not None:
                    self.assertNotIn(key, observed)
                    self.assertIn(key, network.inspect(observed).pending)
                    observed[key] = facts[key]
                    paid += costs[key] * weight
                self.assertEqual(planned.state_for(observed), target)
            self.assertEqual(planned.expected_cost, Fraction(paid, sum(c.weight for c in cases)))
            global_optimum = Space(axes, cases).decide({}, sum(costs.values()))
            self.assertAlmostEqual(planned.expected_cost, global_optimum.expected_cost)

    def test_disjoint_functions_with_correlated_inputs_need_not_have_additive_optima(self):
        axes = tuple(Axis(k, k) for k in "abc")
        echo = ProjectionNode("L", ("a",), {(0,): "0", (1,): "1"})
        graph = ProjectionNetwork.compile(axes, (echo, binary("R", "bc", 14)), outputs=("L", "R"))
        planned = graph.plan_independent()
        self.assertEqual(planned.expected_cost, Fraction(5, 2))
        rows = []
        for a, b, c in product((0, 1), repeat=3):
            weight = (9 if b != a else 1) * (9 if c == a else 1)
            facts = dict(zip("abc", map(str, (a, b, c))))
            rows.append(Case(facts, str(a) + str(b or c), weight))
        best = Space(axes, rows).decide({}, 3)
        self.assertAlmostEqual(best.expected_cost, 2.1)
        self.assertLess(best.expected_cost, planned.expected_cost)

    def test_shared_axes_merge_transitively_and_limits_never_replace_the_network(self):
        axes = tuple(Axis(k, k) for k in "abcd")
        nodes = tuple(binary(k, pair, 6) for k, pair in zip("uvw", ("ab", "bc", "cd")))
        network = ProjectionNetwork.compile(axes, nodes, outputs=tuple("uvw"))
        self.assertIsNone(network.expected_cost)
        with self.assertRaises(OverflowError):
            network.plan_independent(cell_limit=15)
        with self.assertRaises(OverflowError):
            network.plan_independent(search_limit=2)
        planned = network.plan_independent(cell_limit=16)
        self.assertEqual([p.axes for p in planned.plans], [tuple("abcd")])
        self.assertNotEqual(network.fingerprint, planned.fingerprint)
        self.assertEqual(network.state_for(dict.fromkeys("abcd", 1)), dict.fromkeys("uvw", "0"))
        for invalid in ({}, dict.fromkeys("abcd", (-1, 2)), dict.fromkeys("abcd", (0, True))):
            with self.assertRaises(ValueError):
                network.plan_independent(invalid)
        self.assertIsNone(network.plans)

    def test_local_order_reacts_to_cost_and_survives_withdrawal(self):
        axes = (Axis("a", "a"), Axis("b", "b", cost=2))
        graph = ProjectionNetwork.compile(axes, (binary("result", "ab", 14),), outputs=("result",))
        planned = graph.plan_independent({"a": (99, 0), "b": (0, 99)})
        self.assertEqual(graph.inspect({}).next_axis, "a")
        self.assertEqual(planned.inspect({}).next_axis, "b")
        session = Lantern(axes, version="v").session(reader=lambda *_: Observation("known", 1, "doc"))
        session.ask(Task("id", ("a",)), limits=Limits(read_budget=0))
        bound = session.projection_network(planned)
        self.assertEqual(bound.advance(read_budget=1).status, "read_limit")
        first = bound.advance(read_budget=2)
        self.assertEqual((first.read, first.spent), (("b",), 2))
        again = bound.advance(withdraw=("b",), read_budget=1)
        self.assertEqual((again.read, again.state), (("a",), first.state))


class CompositionStudyTests(unittest.TestCase):
    def test_same_graph_with_different_protected_questions(self):
        self.assertEqual(output_comparison(),
                         dict(single_plan="limit", blocks=32, cells=128, search_states=288,
                              single_pending=0, pairs_pending=62))

    def test_order_changes_size_but_not_equality_and_large_tables_are_never_required(self):
        small = equality_network(4)
        wide = equality_network(4, grouped=True)
        self.assertLess(small.branches, wide.branches)
        for x in product((0, 1), repeat=8):
            values = {axis.key: v for axis, v in zip(small.axes, x)}
            self.assertEqual(wide.state_for(values), small.state_for(values))
            self.assertEqual(small.state_for(values)[small.outputs[0]], str(int(x[::2] == x[1::2])))
        large = equality_network(32)
        self.assertEqual((large.cells, large.branches), (252, 96))
        with self.assertRaises(OverflowError):
            large.plan_independent()
        self.assertEqual(large.state_for({"a31": 1, "b31": 0}), {large.outputs[0]: "0"})
        self.assertIsNone(large.state_for({"a31": 1}))
        results = scaling()
        self.assertEqual(results[-1]["status"], "limit")
        self.assertEqual(results[-2]["status"], "complete")

    def test_session_replays_and_hindsight_lower_bounds(self):
        for name in DATASETS:
            with self.subTest(name=name):
                report = replay(name)
                extra, check = report["independent"], report["certificates"]
                self.assertEqual(report["partial_checked"], 729)
                self.assertEqual(report["differences"], 0)
                self.assertEqual(extra["differences"], 0)
                self.assertEqual(report["direct"]["cells"], 16)
                self.assertEqual(extra["cells"], 16)
                self.assertEqual(extra["search_states"], 54)
                self.assertEqual(check["test_floor"], extra["reads"])
                self.assertEqual(check["test_at_floor"], report["samples"])
                self.assertEqual(check["same_reductions"], check["shorter"])
                self.assertEqual(check["old_reducible"], check["shorter"])
                self.assertEqual(check["codes_above_floor"], 0 if name == "digits" else 8)
                for histogram in (report["histogram"], extra["histogram"]):
                    self.assertEqual(sum(histogram.values()), report["samples"])
