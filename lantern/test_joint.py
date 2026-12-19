"""Joint extension search on symbolic rules. No network calls or external datasets."""

from itertools import combinations, product
import json
from unittest import TestCase

from .framework import Axis, Limits, Observation, Task
from .test_evolution import bind, read
from .test_framework import task
from .test_inquiry import op, slot, supplied
from .test_reflection import domain


def coverage(groups, goals):
    methods = [op(k+g, (k,), g) for k, group in groups.items() for g in group]
    return domain({"a": slot("raw")}, methods, {g: slot(g) for g in goals})


class JointTests(TestCase):
    def setUp(self):
        self.app = coverage({"A": "uvwx", "B": "uvy", "C": "wxz"}, "uvwxyz")
        self.t = task(*"uvwxyz")

    def joint(self, **opts):
        return self.app.evolve(self.t, reader=read, bind=bind, max_new_axes=2,
                               strategy="joint", **opts)

    def test_two_complementary_changes_beat_the_best_single_addition(self):
        first = self.app.evolve(self.t, reader=read, bind=bind, max_new_axes=2)
        self.assertEqual(len(first.result.answers), 5)
        out = self.joint()
        comparison = out.comparison
        self.assertEqual((out.stop, len(out.result.answers)), ("resolved", 6))
        self.assertEqual(set(out.app.axes), {"a", "B", "C"})
        self.assertEqual((comparison.candidates, comparison.attempted, out.spent), (6, 6, 3))
        self.assertEqual(set(comparison.observed), set("ABC"))
        self.assertTrue(comparison.optimal)
        self.assertEqual([(len(p.added), p.score) for p in comparison.frontier],
                         [(0, 0), (1, 4), (2, 6)])
        picked = out.history[comparison.selected]
        self.assertEqual(picked.version, out.app.version)
        self.assertEqual(len(picked.hypotheses), 2)
        self.assertEqual(sum(h.decision == "accepted" for h in out.history), 1)
        self.assertTrue(all(h.parent == self.app.version for h in out.history[1:]))
        self.assertEqual(json.loads(json.dumps(out.to_dict()))["comparison"]["selected"],
                         comparison.selected)

    def test_tradeoffs_against_enumerating_all_raw_subsets(self):
        for strategy in ("joint", "adaptive"):
            with self.subTest(strategy=strategy):
                self.check_tradeoffs(strategy)

    def check_tradeoffs(self, strategy):
        costs = {"A": 3, "B": 2, "C": 1}
        masks = ["".join(group) for n in range(1, 4) for group in combinations("xyz", n)]
        subsets = [keys for n in range(3) for keys in combinations(costs, n)]
        t = Task("s", ("x", "y", "z"), weights={"x": 1, "y": 2, "z": 4}, protected=("x",))

        def price(q):
            return Axis(q.field.role, q.question, costs[q.field.role])

        for masks_by_axis in product(masks, repeat=3):
            groups = dict(zip(costs, masks_by_axis))
            app = coverage(groups, "xyz")
            out = app.evolve(t, bind=price, reader=read, max_new_axes=2, strategy=strategy)
            self.assertTrue(out.comparison.optimal)
            # This reference uses input incidence only, independent of the
            # proposal grouping, search ordering and the retained trial.
            options = []
            for keys in subsets:
                goals = set().union(*(groups[k] for k in keys))
                options.append((int("x" in goals), sum(t.weights[g] for g in goals),
                                len(keys), sum(costs[k] for k in keys)))
            required, peak = max((p, s) for p, s, _, _ in options)
            for loss in (0, 1, 2, 6):
                best = min((n, -s, c) for p, s, n, c in options if p == required and s >= peak-loss)
                pick = out.comparison.point_for(loss)
                self.assertEqual(pick.protected, required)
                self.assertEqual((len(pick.added), -pick.score, pick.cost), best, (groups, loss))

    def test_loss_can_be_previewed_without_switching_the_retained_version(self):
        out = self.joint(answer_loss=2)
        self.assertEqual((out.stop, set(out.app.axes)), ("within_loss", {"a", "A"}))
        self.assertEqual(out.comparison.point_for(0).added, ("B", "C"))
        self.assertEqual(out.comparison.point_for(6).trial, 0)
        self.assertEqual(out.comparison.point_for(2).trial, out.comparison.selected)
        self.assertEqual(out.result.version, out.app.version)
        with self.assertRaises(ValueError):
            out.comparison.point_for(-1)

    def test_protected_goals_outrank_weight_and_loss(self):
        t = Task("s", ("x", "y"), protected=("y",), weights={"x": 100})
        app = coverage({"X": "x", "Y": "y"}, "xy")
        out = app.evolve(t, reader=read, bind=bind, strategy="joint",
                         max_new_axes=1, answer_loss=1000)
        self.assertEqual(out.result.answers, {"y": 1})
        self.assertEqual(out.comparison.point_for(1000).protected, 1)
        self.assertEqual(out.comparison.point_for(0).added, ("Y",))

    def test_simplification_uses_the_selected_version_not_the_last_trial(self):
        out = self.joint(simplify=True)
        self.assertNotEqual(out.app.version, out.history[-1].version)
        self.assertIs(out.reduction.restore(), out.app)
        self.assertEqual(out.reduction.result.answers, out.result.answers)
        self.assertEqual(out.reduction.plan.dormant_axes, ("a",))
        self.assertEqual(out.spent, 3)
        self.assertEqual(out.checks, sum(t.checks for t in out.history)+out.reduction.checks)

    def test_trial_limit_can_resolve_a_task_without_proving_optimality(self):
        out = self.joint(max_trials=1)
        self.assertEqual((out.stop, out.comparison.status), ("resolved", "trial_limit"))
        self.assertFalse(out.comparison.optimal)
        self.assertEqual(out.comparison.attempted, 1)
        limited = self.joint(limits=Limits(search_limit=1))
        self.assertEqual(limited.comparison.status, "search_limit")
        self.assertFalse(limited.comparison.optimal)

    def test_no_budget_skips_binding_and_reading(self):
        for opts in ({"max_trials": 0}, {"limits": Limits(checks=0)}):
            out = self.app.evolve(self.t, reader=self.fail, bind=self.fail, strategy="joint", **opts)
            self.assertEqual((out.spent, out.comparison.attempted, out.comparison.selected), (0, 0, 0))
            self.assertFalse(out.comparison.optimal)

    def test_unaffordable_bundle_does_not_spend_the_budget_on_a_prefix(self):
        app = coverage({"X": "x", "Y": "y"}, "xy")
        t = Task("s", ("x", "y"), weights={"y": 2})
        out = app.evolve(t, reader=read, bind=bind, strategy="joint", limits=Limits(read_budget=1))
        self.assertEqual((out.spent, out.result.answers), (1, {"y": 1}))
        self.assertEqual((out.comparison.status, out.comparison.pruned), ("read_limit", 2))
        self.assertFalse(out.comparison.optimal)

    def test_incompatible_parameters_do_not_silently_change_greedy(self):
        for opts in ({"strategy": "anything"}, {"answer_loss": 1},
                     {"strategy": "adaptive", "answer_loss": -1},
                     {"strategy": "joint", "answer_loss": True}):
            with self.assertRaises(ValueError):
                self.app.evolve(self.t, reader=self.fail, **opts)


class EvidenceTests(TestCase):
    def test_sibling_disagreement_blocks_even_if_their_union_is_forbidden(self):
        app = coverage({"left": "x", "right": "x"}, "x")
        out = app.evolve(task("x"), bind=bind, strategy="joint", max_new_axes=1,
                         reader=lambda _, a: supplied(1 if a.key == "left" else 2, a.key))
        self.assertEqual((out.stop, out.result), ("conflict", None))
        self.assertIs(out.app, app)
        self.assertEqual(out.history[-1].conflict, ("x",))
        self.assertFalse(out.comparison.optimal)
        self.assertIsNone(out.comparison.selected)
        self.assertIsNone(out.comparison.point_for(0))
        self.assertNotIn("accepted", [t.decision for t in out.history])

    def test_equal_score_uses_full_axis_cost_not_incremental_spending(self):
        app = coverage({"cheap": "x", "dear": "x"}, "x")

        def price(q):
            return Axis(q.field.role, q.question, 1 if q.field.role == "cheap" else 4)

        out = app.evolve(task("x"), reader=read, bind=price, strategy="joint")
        winner = out.comparison.point_for(0)
        self.assertEqual((winner.added, winner.cost), (("cheap",), 1))
        self.assertEqual(out.spent, 5)
        self.assertEqual(out.history[-1].spent, 0)
        self.assertEqual(len(out.comparison.frontier), 2)

    def test_unions_are_deduplicated_and_per_goal_weight_is_counted_once(self):
        app = domain({"a": slot("raw")},
                     [op("x", ("L",), "x"), op("y", ("R",), "y"),
                      op("z", ("L", "R"), "z", check=lambda *_: True)],
                     {k: slot(k) for k in "xyz"})
        out = app.evolve(task(*"xyz"), reader=read, bind=bind, strategy="joint")
        self.assertEqual((out.comparison.candidates, out.comparison.attempted), (3, 3))
        self.assertEqual((out.comparison.point_for(0).score, out.spent), (3, 2))

    def test_unknown_slot_is_charged_only_once_across_alternatives(self):
        app = coverage({"unknown": "x", "other": "y"}, "xy")
        seen = []

        def reader(_, a):
            seen.append(a.key)
            return Observation("unknown") if a.key == "unknown" else supplied(2, "source")

        out = app.evolve(task("x", "y"), reader=reader, bind=bind, strategy="joint")
        self.assertEqual(out.result.answers, {"y": 2})
        self.assertCountEqual(seen, ("unknown", "other"))
        self.assertEqual((out.comparison.pruned, out.spent), (1, 2))
        self.assertNotIn("unknown", out.app.axes)

    def test_model_hypothesis_is_not_a_score_without_verification(self):
        app = domain({"a": slot("raw")}, [op("bad", ("new",), "answer", check=lambda *_: False)])
        out = app.evolve(task("x"), reader=read, strategy="joint")
        self.assertEqual((out.stop, out.comparison.selected), ("no_gain", 0))
        self.assertEqual(out.comparison.frontier[0].score, 0)
        silent = app.evolve(task("x"), reader=read, proposer=lambda *_: (), strategy="joint")
        self.assertEqual(silent.comparison.status, "not_proposed")
        self.assertFalse(silent.comparison.optimal)

    def test_source_confirmation_is_still_required(self):
        app = coverage({"left": "x", "right": "x"}, "x")
        t = Task("s", ("x",), confirm=("x",))
        same = app.evolve(t, reader=lambda *_: supplied(2, "one"), strategy="joint")
        self.assertFalse(same.result.answers)
        self.assertEqual(same.comparison.selected, 0)
        both = app.evolve(t, reader=read, strategy="joint")
        self.assertEqual(both.result.audit[0].status, "disjoint_sources")
        self.assertEqual(both.comparison.point_for(0).score, 1)

    def test_joint_activation_can_require_no_new_observations(self):
        app = domain({"a": slot("raw")}, [], {"x": slot("x"), "y": slot("y")},
                     reserve=[op("one", ("raw",), "x"), op("two", ("raw",), "y")])
        out = app.evolve(task("x", "y"), {"a": 1}, max_new_axes=0, strategy="joint")
        self.assertEqual((out.stop, out.spent), ("resolved", 1))
        p, = out.comparison.frontier
        self.assertEqual((p.added, set(p.activate)), ((), {"one", "two"}))
