"""Independent truth-table oracles for the finite composition theorems."""

from dataclasses import replace
from itertools import product
import json
from random import Random
import unittest

from lantern import Axis, Lantern, Limits, ProjectionNetwork, ProjectionNode, ProjectionTable, Task
from lantern.framework import Observation


AXES = tuple(Axis(k, k) for k in "abc")
CODES = tuple(product((0, 1), repeat=3))
PARTIAL = tuple(product((None, 0, 1), repeat=3))


def partition(rows):
    table = ProjectionTable.compile(AXES, rows)
    return ProjectionNetwork.factor(table, {"both": ("b", "a"), "context": ("c",)})


def opposite(axes, outputs):
    left = ProjectionNode("left", ("a",), {(0,): "no", (1,): "yes"})
    right = ProjectionNode("right", ("a",), {(1,): "no", (0,): "yes"})
    check = ProjectionNode("check", ("left", "right"),
                           {(l, r): "match" if l == r else "conflict"
                            for l, r in product(("no", "yes"), repeat=2)})
    other = ProjectionNode("other", ("b",), {(0,): "unknown", (1,): "known"})
    return ProjectionNetwork.compile(axes, (check, other, left, right), outputs=outputs)


def disjunction(axes):
    rows = {bits: str(int(any(bits))) for bits in product((0, 1), repeat=2)}
    return ProjectionNetwork.compile(axes, [ProjectionNode("or", ("a", "b"), rows)], outputs=("or",))


class CompositionTests(unittest.TestCase):
    def test_multilevel_shared_networks_against_direct_row_lookup(self):
        rng = Random(19)
        for _ in range(18):
            domains = dict.fromkeys("abc", (0, 1))
            layers = []
            for n in range(6):
                key = f"n{n}"
                inputs = tuple(rng.sample(list(domains), 2))
                rows = {x: rng.choice(("yes", "no", "unknown"))
                        for x in product(*(domains[k] for k in inputs))}
                layers.append(ProjectionNode(key, inputs, rows))
                domains[key] = tuple(sorted(set(rows.values())))
            graph = ProjectionNetwork.compile(AXES, reversed(layers), outputs=("n4", "n5"))
            scheduled = graph.plan_independent()
            raw = {}
            for x in CODES:
                values = dict(zip("abc", x))
                for layer in layers:
                    values[layer.key] = layer.rows[tuple(values[i] for i in layer.inputs)]
                raw[x] = values
            for partial in PARTIAL:
                observed = {k: v for k, v in zip("abc", partial) if v is not None}
                allowed = [row for row in raw.values() if all(row[k] == v for k, v in observed.items())]
                normal, extra = graph.inspect(observed), scheduled.inspect(observed)
                for layer in layers:
                    candidates = {row[layer.key] for row in allowed}
                    expected = next(iter(candidates)) if len(candidates) == 1 else None
                    self.assertEqual(normal.states[layer.key], expected)
                self.assertEqual(normal.states, extra.states)
                self.assertEqual(set(normal.pending), set(extra.pending))

    def test_every_three_bit_boolean_function_and_partial_assignment(self):
        for mask in range(256):
            rows = {x: str((mask >> i) & 1) for i, x in enumerate(CODES)}
            graph = partition(rows)
            sizes = {n.key: len(set(n.rows.values())) for n in graph.nodes}
            self.assertEqual(sizes["both"], len({(rows[a, b, 0], rows[a, b, 1])
                                                 for a, b in product((0, 1), repeat=2)}))
            self.assertEqual(sizes["context"], len({tuple(rows[a, b, c]
                                                          for a, b in product((0, 1), repeat=2))
                                                    for c in (0, 1)}))
            self.assertEqual(graph.cells, 6 + sizes["both"] * sizes["context"])
            for partial in PARTIAL:
                observed = {k: v for k, v in zip("abc", partial) if v is not None}
                allowed = [x for x in CODES if all(p is None or b == p for p, b in zip(partial, x))]
                labels = {rows[x] for x in allowed}
                needed = tuple(k for i, k in enumerate("abc") if partial[i] is None and
                               any(rows[x] != rows[x[:i] + (1 - x[i],) + x[i+1:]] for x in allowed))
                actual = graph.inspect(observed)
                self.assertEqual(actual.pending, needed, (mask, partial))
                self.assertEqual(actual.state, {"combined": next(iter(labels))} if len(labels) == 1
                                 else None, (mask, partial))

    def test_threshold_needs_three_states_until_the_output_contract_changes(self):
        rows = {(a, b, c): str(int((a or b) if c else (a and b))) for a, b, c in CODES}
        network = partition(rows)
        summary = next(n.rows for n in network.nodes if n.key == "both")
        self.assertEqual(len(set(summary.values())), 3)
        self.assertEqual(summary[0, 1], summary[1, 0])
        self.assertNotEqual(summary[1, 0], summary[1, 1])
        protected = partition({x: y + "/" + str(x[0]) for x, y in rows.items()})
        self.assertEqual(len(set(next(n.rows for n in protected.nodes if n.key == "both").values())), 4)

    def test_shared_input_preserves_joint_possibilities_and_protected_order(self):
        check = opposite(AXES, ("check",))
        pair = opposite(AXES, ("right", "left", "check"))
        self.assertEqual(check.state_for({}), {"check": "conflict"})
        self.assertEqual(check.support({}), ())
        self.assertEqual(check.branches, 0)
        self.assertIsNone(pair.state_for({}))
        self.assertEqual(pair.inspect({}).pending, ("a",))
        self.assertNotEqual(check.fingerprint, pair.fingerprint)
        self.assertEqual(list(pair.state_for({"a": 0}).items()),
                         [("right", "yes"), ("left", "no"), ("check", "conflict")])
        self.assertEqual(pair.support({"a": 1, "c": 0}), ("a",))

    def test_reconverging_nodes_with_overlapping_inputs_and_late_observations(self):
        left = ProjectionNode("ab", ("a", "b"), {(a, b): str(a * b)
                                                  for a, b in product((0, 1), repeat=2)})
        right = ProjectionNode("bc", ("b", "c"), {(b, c): str(b * c)
                                                   for b, c in product((0, 1), repeat=2)})
        top = ProjectionNode("top", ("ab", "bc", "b"),
                             {(u, v, b): f"{u}{v}" if b else "unsupported"
                              for u, v, b in product("01", "01", (0, 1))})
        network = ProjectionNetwork.compile(AXES, (top, left, right), outputs=("top",))
        self.assertEqual(network.inspect({"b": 0}).state, {"top": "unsupported"})
        for a, b, c in CODES:
            values = dict(zip("abc", (a, b, c)))
            expected = {"top": f"{a}{c}" if b else "unsupported"}
            self.assertEqual(network.state_for(values), expected)
            keep = network.support(values)
            self.assertEqual(network.state_for({k: values[k] for k in keep}), expected)
            for deleted in keep:
                self.assertIsNone(network.state_for({k: values[k] for k in keep if k != deleted}))
        self.assertIsNone(network.support({}))

    def test_explicit_budget_exact_boundary_and_registration_invariance(self):
        graph = opposite(AXES, ("left", "check"))
        reordered = ProjectionNetwork.compile(AXES, reversed(graph.nodes), outputs=graph.outputs,
                                              work_limit=graph.work)
        self.assertEqual(graph.fingerprint, reordered.fingerprint)
        self.assertEqual(graph.work, reordered.work)
        with self.assertRaises(OverflowError):
            ProjectionNetwork.compile(AXES, graph.nodes, outputs=graph.outputs, work_limit=graph.work - 1)
        for invalid in (0, True, -1):
            with self.assertRaises(ValueError):
                ProjectionNetwork.compile(AXES, graph.nodes, outputs=graph.outputs, work_limit=invalid)

    def test_incomplete_domains_cycles_invalid_bits_and_ambiguous_blocks_are_refused(self):
        echo = ProjectionNode("echo", ("a",), {(0,): "L", (1,): "H"})
        for bad in ({"x": ("a", "b")}, {"x": ("a", "b"), "y": ("b", "c")},
                    {"x": (), "y": tuple("abc")}):
            with self.assertRaises(ValueError):
                ProjectionNetwork.factor(ProjectionTable.compile(AXES, dict.fromkeys(CODES, "ok")), bad)
        for invalid in (ProjectionNode("end", ("echo",), {("L",): "low"}),
                        ProjectionNode("end", ("end",), {("L",): "cycle"}),
                        ProjectionNode("end", ("missing",), {(0,): "x"}),
                        ProjectionNode("end", ("a",), {("0",): "x", ("1",): "y"})):
            with self.assertRaises(ValueError):
                ProjectionNetwork.compile(AXES, (echo, invalid), outputs=("end",))
        for invalid in ((), ("bad",), ("echo", "echo")):
            with self.assertRaises(ValueError):
                ProjectionNetwork.compile(AXES, (echo,), outputs=invalid)
        with self.assertRaises(ValueError):
            ProjectionNode("bad", ("a",), {(False,): "bad"})
        network = disjunction(AXES)
        for values in ({"ab": 1}, {"a": False}, {"a": "1"}, {"a": 2}):
            with self.assertRaises(ValueError):
                network.inspect(values)


class BoundNetworkTests(unittest.TestCase):
    def session(self, axes, reader=None):
        session = Lantern(axes, version="test").session(reader=reader)
        session.ask(Task("item", ("a",)), limits=Limits(read_budget=0))
        return session

    def test_cost_order_shared_payment_withdrawal_and_no_leak_into_another_binding(self):
        axes = (replace(AXES[0], cost=4), AXES[1])
        calls = []

        def reader(task, axis):
            calls.append(axis.key)
            return Observation("known", 0, "doc-" + axis.key)

        session = self.session(axes, reader)
        graph = opposite(axes, ("left", "right", "check", "other"))
        binding = session.projection_network(graph)
        first = binding.advance(read_budget=3)
        self.assertEqual((first.status, first.next_axis, first.read, first.spent),
                         ("read_limit", "a", ("b",), 1))
        self.assertIsNone(first.state)
        self.assertEqual(first.review.states["check"], "conflict")
        full = binding.advance(read_budget=4)
        self.assertEqual((full.status, full.read, full.reused, full.spent), ("settled", ("a",), ("b",), 4))
        self.assertEqual(full.evidence["a"].source, "doc-a")
        self.assertEqual(graph.support(full.observed), ("a", "b"))
        json.dumps(full.to_dict())
        dropped = binding.advance(withdraw=("a",))
        self.assertEqual(dropped.status, "needs_evidence")
        self.assertEqual(dropped.review.states,
                         {"check": "conflict", "left": None, "right": None, "other": "unknown"})
        self.assertIsNone(binding.advance().state)
        self.assertEqual(dropped.observed, {"b": 0})
        self.assertEqual(session.projection_network(graph).advance(read_budget=0).state, full.state)
        self.assertEqual(calls, ["b", "a"])

    def test_unknown_axis_can_be_bypassed_only_when_another_answer_proves_the_result(self):
        for b in (0, 1):
            def reader(task, axis):
                return Observation("unknown") if axis.key == "a" else Observation("known", b, "B")

            graph = disjunction(AXES)
            binding = self.session(AXES, reader).projection_network(graph)
            result = binding.advance()
            self.assertEqual((result.read, result.spent), (("a", "b"), 2))
            self.assertEqual(result.state, {"or": "1"} if b else None)
            self.assertEqual(result.status, "settled" if b else "unknown")
            self.assertEqual(binding.advance().spent, 0)

    def test_conflict_stale_and_invalid_binding_cannot_publish_a_result(self):
        graph = disjunction(AXES)
        for status in ("conflict", "outside"):
            session = self.session(AXES, lambda *_: Observation(status, source="test"))
            blocked = session.projection_network(graph).advance()
            self.assertEqual((blocked.status, blocked.read, blocked.state), (status, ("a",), None))
        session = self.session(AXES)
        bound = session.projection_network(graph)
        self.assertEqual(bound.advance().status, "needs_evidence")
        with self.assertRaises(ValueError):
            bound.advance(withdraw=("missing",))
        with self.assertRaises(ValueError):
            bound.advance(read_budget=True)
        with self.assertRaises(ValueError):
            session.projection_network(disjunction((replace(AXES[0], cost=3), *AXES[1:])))
        session._clear()
        session.ask(Task("item", ("a",)), limits=Limits(read_budget=0))
        self.assertEqual(bound.advance().status, "stale")
