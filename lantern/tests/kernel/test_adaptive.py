"""Successive structural reviews on abstract rules, with no external reader."""

from dataclasses import replace
import json
from unittest import TestCase

from lantern.framework import Axis, Limits, Observation, Task
from lantern.tests.support import bind, read
from lantern.tests.support import task
from lantern.tests.support import op, slot, supplied
from lantern.tests.support import coverage
from lantern.tests.support import domain


def gated_domain(witnesses, alternatives):
    # The attempted derivation of y is held until x has independent support.
    # Only after that derivation fails can reflection offer other ways to y.
    ops = [op("original", ("raw",), "x"),
           *(op(k, (k,), "x") for k in witnesses),
           op("via", ("x",), "y", check=lambda *_: False), *alternatives]
    return domain({"a": slot("raw")}, ops, {"x": slot("x"), "y": slot("y")})


class AdaptiveTests(TestCase):
    def setUp(self):
        self.app = gated_domain(("first", "second"), [op("direct", ("second", "other"), "y")])
        self.t = Task("s", ("x", "y"), confirm=("x",))

    def search(self, *, reader=read, bind=bind, max_new_axes=2, **options):
        return self.app.evolve(self.t, reader=reader, bind=bind, strategy="adaptive",
                               max_new_axes=max_new_axes, **options)

    def test_a_later_review_makes_a_tied_alternative_essential(self):
        original = self.app.run(self.t, reader=read)
        report = self.app.reflect(self.t, original)
        self.assertEqual(report.findings[1].reason, "awaiting_confirmation")
        self.assertEqual({h.goal for h in report.hypotheses}, {"x"})
        for strategy in ("greedy", "joint"):
            out = self.app.evolve(self.t, reader=read, bind=bind, strategy=strategy, max_new_axes=2)
            self.assertEqual(out.result.answers, {"x": 1})

        out = self.search()
        cmp = out.comparison
        self.assertEqual((out.stop, out.result.answers), ("resolved", {"x": 1, "y": 2}))
        self.assertEqual((cmp.strategy, cmp.status, cmp.optimal), ("adaptive", "complete", True))
        self.assertEqual(out.result.audit[0].status, "disjoint_sources")
        self.assertEqual(set(out.app.axes), {"a", "second", "other"})
        self.assertEqual(set(self.app.axes), {"a"})
        self.assertEqual([p.added for p in cmp.frontier], [(), ("first",), ("second", "other")])
        self.assertEqual(cmp.frontier[0].path, ())
        path = cmp.point_for(0).path
        self.assertEqual(path, cmp.selected_path)
        self.assertEqual(path[-1], cmp.selected)
        self.assertEqual(path, tuple(i for i, t in enumerate(out.history) if t.decision == "accepted"))
        start, end = (out.history[i] for i in path)
        self.assertEqual((start.parent, end.parent), (self.app.version, start.version))
        self.assertEqual((start.gained, end.gained), (("x",), ("y",)))
        self.assertEqual((start.added, end.added), (("second",), ("other",)))
        self.assertEqual(end.version, out.result.version)
        self.assertEqual(out.history[cmp.point_for(1).trial].decision, "alternative")
        self.assertEqual(json.loads(json.dumps(out.to_dict()))["comparison"]["frontier"][-1]["path"],
                         list(path))

    def test_a_worse_first_solution_does_not_end_the_search(self):
        early = self.search(max_new_axes=3, max_trials=3)
        self.assertEqual((early.stop, early.comparison.status), ("resolved", "trial_limit"))
        self.assertFalse(early.comparison.optimal)
        self.assertEqual(len(early.comparison.point_for(0).added), 3)
        full = self.search(max_new_axes=3, simplify=True)
        self.assertEqual(full.result.answers, early.result.answers)
        self.assertEqual(full.comparison.point_for(0).added, ("second", "other"))
        self.assertIs(full.reduction.restore(), full.app)
        self.assertEqual(full.reduction.result.answers, full.result.answers)
        self.assertNotEqual(full.history[-1].version, full.app.version)
        self.assertEqual(full.checks, sum(t.checks for t in full.history) + full.reduction.checks)

    def test_accounting_includes_failed_branches_but_plan_cost_only_uses_its_own_path(self):
        seen = []

        def price(q):
            role = q.field.role
            return Axis(role, q.question, {"first": 1, "second": 3, "other": 2}[role])

        def reader(_, axis):
            seen.append(axis.key)
            return Observation("known", 1, "private-" + axis.key, "private-quote")

        out = self.search(reader=reader, bind=price, answer_loss=1)
        self.assertEqual((out.stop, out.spent), ("within_loss", 7))
        self.assertCountEqual(seen, ("a", "first", "second", "other"))
        self.assertEqual(out.comparison.point_for(0).cost, 5)
        self.assertEqual(out.comparison.point_for(1).cost, 1)
        self.assertEqual(set(out.app.axes), {"a", "first"})
        self.assertEqual(sum(h.decision == "accepted" for h in out.history), 1)
        self.assertNotIn("private-", json.dumps(out.to_dict()))

    def test_caps_are_cumulative_and_budgets_do_not_reset_on_a_new_parent(self):
        one = self.search(max_new_axes=1)
        self.assertEqual((one.stop, one.result.answers), ("axis_limit", {"x": 1}))
        self.assertTrue(one.comparison.optimal)
        self.assertNotIn("other", one.comparison.observed)
        for limits, reason in [(Limits(read_budget=3), "read_limit"),
                               (Limits(checks=7), "check_limit"),
                               (Limits(search_limit=3), "search_limit")]:
            with self.subTest(reason=reason):
                out = self.search(limits=limits)
                self.assertEqual(out.comparison.status, reason)
                self.assertFalse(out.comparison.optimal)
                self.assertEqual(out.result.answers, {"x": 1})
                self.assertLessEqual(out.checks, limits.checks)
                if limits.read_budget is not None:
                    self.assertLessEqual(out.spent, limits.read_budget)

    def test_a_late_disagreement_or_exclusion_retracts_the_whole_path(self):
        app = gated_domain(("witness",), [op("one", ("left",), "y"), op("two", ("right",), "y")])
        for response, reason in [(supplied(2, "right"), "conflict"),
                                 (Observation("outside", source="right"), "outside")]:
            def reader(_, axis):
                return response if axis.key == "right" else supplied(1, axis.key)

            out = app.evolve(self.t, bind=bind, reader=reader, strategy="adaptive",
                             max_new_axes=2, simplify=True)
            self.assertIn(("y",), [h.gained for h in out.history[:-1]])
            self.assertIs(out.app, app)
            self.assertEqual((out.stop, out.result, out.reduction), (reason, None, None))
            self.assertEqual((out.comparison.selected, out.comparison.frontier), (None, ()))
            self.assertNotIn("accepted", [h.decision for h in out.history])

    def test_one_source_cannot_unlock_new_goals(self):
        out = self.search(reader=lambda *_: supplied(1, "single"))
        self.assertFalse(out.result.answers)
        self.assertNotIn("other", out.comparison.observed)
        self.assertEqual(out.comparison.selected, 0)

    def test_replay_failure_keeps_the_whole_path_uncommitted(self):
        # A stateful callback changes the value's type during independent replay.
        replies = iter((1, True))
        unstable = replace(op("two", ("v",), "y", check=lambda *_: True),
                           derive=lambda _: next(replies))
        app = domain({"a": slot("raw")}, [op("one", ("u",), "x"), unstable],
                     {"x": slot("x"), "y": slot("y")})
        out = app.evolve(task("x", "y"), reader=read, bind=bind, strategy="adaptive",
                         max_trials=2, simplify=True)
        self.assertEqual((out.stop, out.result), ("replay_failed", None))
        self.assertIs(out.app, app)
        self.assertEqual((out.comparison.selected, out.comparison.selected_path), (None, ()))
        self.assertNotIn("accepted", [h.decision for h in out.history])


class IdentityTests(TestCase):
    def test_equivalent_permutations_share_slots_across_reused_temporary_names(self):
        app = coverage({"A": "x", "B": "y", "C": "z"}, "xyz")
        out = app.evolve(task(*"xyz"), strategy="adaptive", reader=read, bind=bind, max_trials=7)
        cmp = out.comparison
        self.assertTrue(cmp.optimal)
        self.assertEqual((cmp.candidates, cmp.attempted, cmp.duplicates), (12, 7, 5))
        self.assertEqual((out.stop, out.spent, len(cmp.point_for(0).path)), ("resolved", 3, 3))
        self.assertEqual({v.role for v in out.app.domain.fields.values()}, {"raw", "A", "B", "C"})
        path = [out.history[i] for i in cmp.point_for(0).path]
        self.assertEqual([h.hypothesis.requests[0].key for h in path], ["ask_1"] * 3)
        self.assertEqual({h.added[0] for h in path}, {"A", "B", "C"})

    def test_distinct_same_role_slots_are_not_merged(self):
        app = domain({"a": slot("raw")}, [op("pair", ("v", "v"), "answer")])
        one = app.evolve(task("x"), strategy="adaptive", reader=self.fail, max_new_axes=1)
        self.assertEqual(one.stop, "axis_limit")
        two = app.evolve(task("x"), strategy="adaptive", reader=read, max_new_axes=2)
        self.assertEqual((two.result.answers, two.spent), ({"x": 2}, 2))
        self.assertEqual(len(two.comparison.point_for(0).added), 2)

    def test_operator_changes_are_distinct_even_without_new_axes(self):
        app = domain({"a": slot("raw")}, [], {"x": slot("x"), "y": slot("y")},
                     reserve=[op("one", ("raw",), "x"), op("two", ("raw",), "y")])
        out = app.evolve(task("x", "y"), {"a": 1}, strategy="adaptive", max_new_axes=0)
        point, = out.comparison.frontier
        self.assertEqual((out.stop, out.spent, out.comparison.duplicates), ("resolved", 1, 1))
        self.assertEqual((point.added, point.cost, set(point.activate)), ((), 0, {"one", "two"}))
        self.assertEqual(len(point.path), 2)
