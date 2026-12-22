"""Reversible structural simplification on symbolic rules, without data files."""

from dataclasses import replace
from itertools import combinations, product
import json
from unittest import TestCase

from lantern.framework import Axis, Lantern, Limits, Observation, Task
from lantern.tests.support import engine, rule, task
from lantern.tests.support import op, slot, supplied
from lantern.tests.support import domain


class FoldingTests(TestCase):
    def test_fold_private_chain_and_keep_each_check_and_its_origin(self):
        app = engine(rule("u", "a"), rule("v", "u", "b"), rule("x", "v", "a"))
        t = task("x")
        simple = app.simplify(t, {"a": 2, "b": 3})
        self.assertEqual((simple.status, simple.spent, simple.checks), ("reduced", 2, 6))
        self.assertEqual(simple.plan.folded, ("u", "v"))
        block, = simple.plan.blocks
        self.assertEqual((block.inputs, block.output), (("a", "b"), "x"))
        self.assertEqual([s.rule for s in block.steps], ["u", "v", "x"])
        self.assertEqual(simple.result.answers, {"x": 7})
        cycle, = simple.result.cycles
        self.assertEqual(cycle.projected, ("a", "b"))
        self.assertEqual([r.proposal.rule for r in cycle.reviews], ["u", "v", "x"])
        self.assertEqual(simple.reopen(t, simple.result.memory), {"x": 7})
        self.assertEqual(simple.run(t, {"a": 1, "b": 3}).answers, {"x": 5})
        self.assertIs(simple.restore(), app)
        with self.assertRaises(ValueError):
            app.reopen(t, simple.result.memory)

    def test_fork_and_requested_intermediate_remain_visible(self):
        app = engine(rule("start", "a"), rule("join", "start"),
                     rule("x", "join"), rule("y", "join"))
        t = task("x", "y")
        simple = app.simplify(t, {"a": 1})
        self.assertEqual(simple.plan.folded, ("start",))
        self.assertEqual([b.output for b in simple.plan.blocks], ["join", "x", "y"])
        self.assertTrue(simple.reopen(t, simple.result.memory).keys() >= {"x", "y"})
        self.assertEqual(app.simplify(task("start", "x", "y"), {"a": 1}).plan.folded, ())

    def test_private_step_failure_prevents_downstream_use(self):
        called = []
        app = engine(rule("u", "a", verify=lambda v, _: v["a"] > 0),
                     rule("x", "u", derive=lambda v: called.append(v["u"]) or v["u"]))
        simple = app.simplify(task("x"), {"a": 1})
        called.clear()
        r = simple.run(task("x"), {"a": -1})
        self.assertEqual((r.status, r.answers, called), ("no_candidate", {}, []))
        self.assertEqual(r.cycles[0].reviews[0].proposal.rule, "u")
        self.assertEqual(r.cycles[0].reviews[0].status, "rejected")

    def test_changed_question_or_revision_reopens_the_original(self):
        app = engine(rule("u", "a"), rule("x", "u"))
        t = task("x")
        simple = app.simplify(t, {"a": 3})
        for other in (task("u"), replace(t, subject="another"), replace(t, revision="2")):
            r = simple.run(other, {"a": 2})
            self.assertEqual((r.version, r.answers[other.goals[0]]), (app.version, 2))
            with self.assertRaises(ValueError):
                simple.reopen(other, simple.result.memory)

    def test_raw_answers_and_unchanged_structure(self):
        simple = engine(keys=("a",)).simplify(task("a"), {"a": False})
        self.assertEqual((simple.status, simple.result.answers), ("unchanged", {"a": False}))
        self.assertEqual(simple.plan.blocks, ())
        self.assertEqual(simple.checks, 0)


class SelectionTests(TestCase):
    def test_joint_choice_against_independent_raw_subset_search(self):
        axes = tuple(Axis(k, k, price) for k, price in zip("abc", (5, 2, 1)))
        subsets = [frozenset(s) for n in (1, 2, 3) for s in combinations("abc", n)]
        t = task("x", "y")
        # Two paths per goal, each requiring a nonempty subset of three inputs.
        for choices in product(combinations(subsets, 2), repeat=2):
            rules = [rule(g, *sorted(s), key=g+str(i), derive=lambda _: 1, verify=lambda *_: True)
                     for g, pair in zip(t.goals, choices) for i, s in enumerate(pair)]
            app = Lantern(axes, rules, version="v")
            for assignment in ("AAA", "AAB", "ABC"):
                source = dict(zip("abc", assignment))

                def sufficient(keys):
                    for left, right in choices:
                        independent = set(map(source.get, left)).isdisjoint(map(source.get, right))
                        if independent and not (left | right) <= keys:
                            return False
                        if not (left <= keys or right <= keys):
                            return False
                    return True

                expected = min((len(s), sum(a.cost for a in axes if a.key in s))
                               for s in subsets if sufficient(s))
                short = app.simplify(t, reader=lambda _, a: supplied(1, source[a.key]))
                self.assertTrue(short.plan.optimal)
                self.assertEqual((len(short.plan.axes), short.plan.cost), expected,
                                 (choices, assignment))
                self.assertEqual(short.result.answers, {"x": 1, "y": 1})

    def test_minimize_unique_axes_across_all_goals_before_cost(self):
        app = Lantern([Axis("a", "a"), Axis("b", "b"), Axis("c", "c", 3)],
                      [rule("x", "a", key="xa"), rule("x", "c", key="xc"),
                       rule("y", "b", key="yb"), rule("y", "c", key="yc")], version="v")
        t = task("x", "y")
        facts = {"a": 1, "b": 1, "c": 1}
        simple = app.simplify(t, facts)
        self.assertEqual((simple.plan.axes, simple.plan.cost, simple.spent), (("c",), 3, 5))
        self.assertEqual(simple.plan.dormant_rules, ("xa", "yb"))
        self.assertEqual((simple.plan.evaluated, simple.plan.optimal), (4, True))
        short = app.simplify(t, facts, limits=Limits(search_limit=1))
        self.assertEqual((short.plan.evaluated, short.plan.optimal), (1, False))
        self.assertEqual(short.result.answers, simple.result.answers)

    def test_confirmed_evidence_survives_even_when_confirmation_was_optional(self):
        app = Lantern([Axis("a", "a", 3), Axis("b", "b"), Axis("c", "c", 2)],
                      [rule("x", k, key="from_"+k) for k in "abc"], version="v")

        def reader(_, axis):
            return supplied(2, "independent" if axis.key == "c" else "same")

        for t in (task("x"), Task("subject", ("x",), confirm=("x",))):
            simple = app.simplify(t, reader=reader)
            self.assertEqual((simple.plan.axes, simple.plan.confirmed), (("b", "c"), ("x",)))
            self.assertEqual(simple.result.audit[0].status, "disjoint_sources")
            self.assertEqual((simple.spent, simple.checks), (6, 5))
            self.assertEqual(simple.plan.dormant_axes, ("a",))

    def test_alias_of_confirmed_goal_stays_gated_after_pruning(self):
        app = engine(rule("x", "a", key="xa"), rule("x", "b", key="xb"),
                     replace(rule("x", "c", "d", key="xc"), expression="both"),
                     replace(rule("z", "c", "d"), expression="both"),
                     rule("y", "z"), keys=("a", "b", "c", "d"))
        t = Task("s", ("x", "y"), confirm=("x",))

        def reader(_, axis):
            return supplied(2 if axis.key in "ab" else 1, "left" if axis.key in "ac" else "right")

        simple = app.simplify(t, reader=reader)
        self.assertEqual(simple.plan.dormant_rules, ("xc",))
        self.assertNotIn("z", simple.plan.folded)
        self.assertEqual(simple.result.cycles[0].intersections, ("xa", "xb"))
        self.assertEqual(simple.result.answers, {"x": 2, "y": 2})

    def test_no_reduction_before_full_review_and_confirmation(self):
        app = engine(rule("x", "a", key="p"), rule("x", "b", key="q"))
        t = Task("s", ("x",), confirm=("x",))
        for simple, expected in (
                (app.simplify(t, {"a": 1, "b": 1}), "needs_confirmation"),
                (app.simplify(task("x"), reader=lambda _, a: supplied(int(a.key == "a"), a.key),
                              limits=Limits(review="available")), "conflict"),
                (app.simplify(task("x"), {"a": 1, "b": 2}, limits=Limits(read_budget=1)), "read_limit"),
                (app.simplify(task("x")), "needs_evidence")):
            self.assertEqual((simple.status, simple.plan), (expected, None))
            self.assertIs(simple.restore(), app)

    def test_replay_has_a_real_check_budget(self):
        app = engine(rule("u", "a"), rule("x", "u"))
        simple = app.simplify(task("x"), {"a": 1}, limits=Limits(checks=3))
        self.assertEqual((simple.status, simple.plan, simple.result), ("check_limit", None, None))
        self.assertLessEqual(simple.checks, 3)
        success = app.simplify(task("x"), {"a": 1}, limits=Limits(checks=4))
        self.assertEqual(success.checks, 4)
        self.assertEqual(success.run(task("x"), {"a": 1}, limits=Limits(checks=1)).status, "check_limit")

    def test_replay_detects_hidden_state_and_type_changes(self):
        replies = iter((1, True))
        app = engine(rule("x", "a", derive=lambda _: next(replies), verify=lambda *_: True))
        simple = app.simplify(task("x"), {"a": 1})
        self.assertEqual((simple.status, simple.plan, simple.result), ("replay_failed", None, None))


class RestorationTests(TestCase):
    def setUp(self):
        self.app = engine(rule("x", "a", key="first"), rule("x", "b", key="second"))
        self.t = task("x")
        self.short = self.app.simplify(self.t, {"a": 3, "b": 3})

    def test_new_facts_and_full_review_can_still_expose_conflict(self):
        self.assertEqual(self.short.plan.axes, ("a",))
        r = self.short.run(self.t, {"a": 3, "b": 9}, limits=Limits(review="available"))
        self.assertEqual((r.status, r.answers, r.version), ("conflict", {}, self.app.version))
        r = self.short.run(self.t, reader=lambda _, a: supplied(a.key == "a", a.key))
        self.assertEqual((r.status, r.version), ("conflict", self.app.version))

    def test_parked_rule_can_challenge_using_retained_inputs(self):
        app = engine(rule("x", "a", key="direct"),
                     rule("x", "a", key="other", derive=lambda v: 1, verify=lambda *_: True))
        simple = app.simplify(self.t, {"a": 1})
        self.assertEqual(simple.plan.dormant_rules, ("other",))
        self.assertEqual(simple.run(self.t, {"a": 2}).status, "conflict")

    def test_missing_shortcut_reopens_once_and_shares_budget(self):
        seen = []

        def reader(_, a):
            seen.append(a.key)
            return Observation("unknown") if a.key == "a" else supplied(5, "source")

        r = self.short.run(self.t, reader=reader, limits=Limits(review="available", read_budget=2))
        self.assertEqual((r.answers, r.spent, seen), ({"x": 5}, 2, ["a", "b"]))
        seen.clear()
        r = self.short.run(self.t, reader=reader, limits=Limits(review="available", read_budget=1))
        self.assertEqual((r.status, r.spent, seen), ("read_limit", 1, ["a"]))

    def test_available_review_uses_only_the_selected_route(self):
        seen = []

        def reader(_, axis):
            seen.append(axis.key)
            return supplied(3, "same")

        r = self.short.run(self.t, reader=reader, limits=Limits(review="available"))
        self.assertEqual((seen, r.version, r.spent), (["a"], self.short.plan.version, 1))

    def test_evolution_can_finish_with_a_verified_reduction(self):
        app = domain({"a": slot("raw"), "d": slot("unrelated")}, [
            op("join", ("raw", "extra"), "m"), op("finish", ("m",), "answer")])
        calls = []

        def read(_, axis):
            calls.append(axis.key)
            return Observation("known", 2, "private-source", "private-quote")

        out = app.evolve(self.t, reader=read, simplify=True, limits=Limits(read_budget=2, checks=4))
        simple = out.reduction
        self.assertEqual((calls, out.spent, out.checks), (["a", "ask_1"], 2, 4))
        self.assertEqual((simple.spent, simple.checks), (0, 2))
        self.assertIs(simple.restore(), out.app)
        self.assertEqual(simple.result.answers, out.result.answers)
        self.assertEqual(simple.plan.folded, ("join(a,ask_1)",))
        self.assertNotIn("private-", json.dumps(out.to_dict()))
        limited = app.evolve(self.t, reader=read, simplify=True, limits=Limits(checks=2))
        self.assertEqual((limited.stop, limited.reduction.status), ("resolved", "check_limit"))
        self.assertIsNone(limited.reduction.plan)
        self.assertEqual(limited.result.answers, {"x": 4})
