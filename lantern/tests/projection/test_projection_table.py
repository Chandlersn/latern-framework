"""State-preserving short paths and ordinary session evidence accounting."""

from dataclasses import replace
from itertools import combinations, product
import unittest

from lantern import Axis, Case, Lantern, Limits, ProjectionTable, Space, Task
from lantern.framework import Observation


AXES = (Axis("a", "first?"), Axis("b", "second?", cost=3), Axis("c", "third?", cost=2))
CODES = tuple(product((0, 1), repeat=3))


def plan(**kw):
    return ProjectionTable.compile(AXES, {bits: "agree" if bits[0] == 0 else
                                         ("conflict" if bits[1] else "unknown")
                                         for bits in CODES}, **kw)


class ProjectionTableTests(unittest.TestCase):
    def test_all_three_bit_functions_match_an_independent_minimum_cost_solver(self):
        weights = {code: n for n, code in enumerate(CODES)}
        for mask in range(256):
            labels = {bits: str((mask >> i) & 1) for i, bits in enumerate(CODES)}
            table = ProjectionTable.compile(AXES, labels, frequencies=weights)
            self.assertTrue(table.tree_complete)
            actual = 0
            cases = []
            for bits, expected in labels.items():
                values = {axis.key: bit for axis, bit in zip(AXES, bits)}
                observed = {k: values[k] for k in table.retained}
                self.assertEqual(table.state_for(observed), expected)
                visited = []

                def read(i):
                    self.assertNotIn(i, visited)
                    visited.append(i)
                    return bits[i]

                self.assertEqual(table.tree.evaluate(read), expected)
                self.assertEqual(table.tree.label_for(dict(enumerate(bits))), expected)
                mass = max(1, weights[bits])
                actual += mass * sum(AXES[i].cost for i in visited)
                cases.append(Case({k: str(v) for k, v in values.items()}, expected, mass))
            decision = Space(AXES, cases).decide({}, sum(a.cost for a in AXES))
            self.assertEqual(actual, table.tree.query_cost)
            self.assertAlmostEqual(actual, decision.expected_cost * sum(c.weight for c in cases))
            for size in range(len(table.retained)):
                for subset in combinations(range(3), size):
                    codes = {tuple(bits[i] for i in subset) for bits in CODES}
                    pairs = {(tuple(bits[i] for i in subset), labels[bits]) for bits in CODES}
                    self.assertGreater(len(pairs), len(codes))

    def test_calibration_cannot_hide_an_unseen_conflict_or_collapse_abstentions(self):
        table = plan(frequencies={(1, 0, 0): 500})
        self.assertEqual(table.retained, ("a", "b"))
        self.assertIsNone(table.state_for({"a": 1}))
        self.assertEqual(table.state_for({"a": 0}), "agree")
        self.assertEqual(table.state_for({"a": 1, "b": 1}), "conflict")
        self.assertEqual(table.state_for({"a": 1, "b": 0}), "unknown")
        self.assertNotEqual(plan().fingerprint, table.fingerprint)

    def test_search_limit_keeps_a_safe_fallback_without_an_optimality_claim(self):
        limited = plan(search_limit=1)
        self.assertFalse(limited.tree_complete)
        self.assertEqual(limited.tree_states, 1)
        for row in CODES:
            self.assertEqual(limited.tree.evaluate(row.__getitem__),
                             plan().tree.evaluate(row.__getitem__))

    def test_minimal_support_only_uses_the_observed_branch_and_honors_cost(self):
        labels = {bits: str(int(any(bits))) for bits in CODES}
        table = ProjectionTable.compile(AXES, labels)
        observed = {"b": 1, "c": 1}
        proof = table.minimal_support(observed)
        self.assertEqual((proof.state, proof.retained, proof.cost), ("1", ("c",), 2))
        self.assertTrue(proof.optimal)
        self.assertIsNone(table.minimal_support({"b": 0}))
        partial = table.minimal_support(observed, search_limit=1)
        self.assertFalse(partial.optimal)
        self.assertEqual(partial.evaluated, 1)
        self.assertEqual(table.state_for({k: observed[k] for k in partial.retained}), proof.state)
        constant = ProjectionTable.compile(AXES, dict.fromkeys(CODES, "same"))
        self.assertEqual(constant.minimal_support({}).retained, ())

    def test_reject_incomplete_untyped_or_incompatible_inputs(self):
        labels = dict.fromkeys(CODES, "same")
        for wrong in (dict.fromkeys(CODES[:-1], "label"), {**labels, (1, 1, 2): "extra"}):
            with self.assertRaises(ValueError):
                ProjectionTable.compile(AXES, wrong)
        for kwargs in (dict(frequencies={(1, 1, 0): -1}), dict(frequencies={(False, 1, 0): 1}),
                       dict(search_limit=True)):
            with self.assertRaises(ValueError):
                ProjectionTable.compile(AXES, labels, **kwargs)
        for answers in ({"a": "0"}, {"a": True}, {"x": 1}):
            with self.assertRaises(ValueError):
                plan().state_for(answers)
        with self.assertRaises(ValueError):
            plan().tree.evaluate(lambda _: True)
        with self.assertRaises(ValueError):
            ProjectionTable.compile((AXES[0], AXES[0], AXES[1]), labels)

    def test_session_pauses_before_spend_and_does_not_allow_rewriting_evidence(self):
        calls = []

        def reader(task, axis):
            calls.append(axis.key)
            return Observation("known", 1, "source")

        session = Lantern(AXES, version="v1").session(reader=reader)
        task = Task("one", ("a",))
        session.ask(task, limits=Limits(read_budget=0))
        bound = session.condition_tree(plan())
        paused = bound.advance(read_budget=1)
        self.assertEqual((paused.status, paused.read, paused.spent), ("read_limit", ("a",), 1))
        self.assertIsNone(paused.label)
        self.assertEqual(bound.advance(read_budget=2).spent, 0)
        with self.assertRaises(ValueError):
            bound.advance({0: 0})
        with self.assertRaises(ValueError):
            bound.advance(read_budget=False)
        final = bound.advance(read_budget=3)
        self.assertEqual((final.label, final.read, final.spent), ("conflict", ("b",), 3))
        fresh = session.condition_tree(plan())
        with self.assertRaises(ValueError):
            fresh.advance({0: 0})
        again = fresh.advance(read_budget=0)
        self.assertEqual((again.reused, again.label), (("a", "b"), "conflict"))
        self.assertEqual(calls, ["a", "b"])

    def test_session_rejects_changed_axis_and_abstains_on_unknown_read(self):
        session = Lantern(AXES, version="v1").session(reader=lambda *_: Observation("unknown"))
        session.ask(Task("one", ("a",)), limits=Limits(read_budget=0))
        with self.assertRaises(ValueError):
            session.condition_tree(plan(), {0: "a", 1: "c", 2: "b"})
        variant = replace(plan(), axes=(replace(AXES[0], question="different?"), *AXES[1:]))
        with self.assertRaises(ValueError):
            session.condition_tree(variant)
        result = session.condition_tree(plan()).advance()
        self.assertEqual((result.status, result.spent, result.label), ("unknown", 1, None))

    def test_later_evidence_expires_a_contradicted_branch_only(self):
        session = Lantern(AXES, version="v1").session(
            reader=lambda *_: Observation("known", 1, "source"))
        session.ask(Task("one", ("a",)), limits=Limits(read_budget=0))
        table = plan()
        early = session.condition_tree(table)
        self.assertEqual(early.advance({0: 0}).label, "agree")
        matching = session.condition_tree(table)
        self.assertEqual(matching.advance({0: 1}, read_budget=0).status, "read_limit")
        measured = session.condition_tree(table).advance()
        self.assertEqual((measured.label, measured.read), ("conflict", ("a", "b")))
        stale = early.advance()
        self.assertEqual((stale.status, stale.reason, stale.label, stale.spent),
                         ("stale", "evidence_changed", None, 0))
        self.assertEqual(early.advance().status, "stale")
        recovered = matching.advance(read_budget=0)
        self.assertEqual((recovered.label, recovered.reused), ("conflict", ("b",)))

    def test_clearing_disputed_evidence_expires_bindings_even_if_the_scope_returns(self):
        session = Lantern(AXES, version="v1").session()
        task = Task("one", ("a",))
        session.ask(task, limits=Limits(read_budget=0))
        bound = session.condition_tree(plan())
        self.assertEqual(bound.advance({0: 0}).label, "agree")
        session._clear()
        session.ask(task, limits=Limits(read_budget=0))
        fresh = session.condition_tree(plan())
        self.assertEqual(bound.scope, fresh.scope)
        self.assertEqual(bound.advance().status, "stale")
        self.assertEqual(fresh.advance().status, "needs_evidence")

    def test_reader_cannot_start_a_second_read_on_the_same_session(self):
        def reader(task, axis):
            with self.assertRaises(RuntimeError):
                bound.advance()
            return Observation("known", 0, "source")

        session = Lantern(AXES, version="v1").session(reader=reader)
        session.ask(Task("one", ("a",)), limits=Limits(read_budget=0))
        bound = session.condition_tree(plan())
        self.assertEqual(bound.advance().read, ("a",))
        self.assertEqual(bound.advance().spent, 0)
