"""Replay from a jointly chosen set of observations, without model calls."""

from dataclasses import replace
from itertools import combinations, product
import json
from unittest import TestCase
from unittest.mock import Mock

from lantern.studies.agnes_experiment import REVISED_DESK, Session, distill_questions
from lantern.framework import Axis, Lantern, Limits, Observation
from lantern.tests.support import bind, read
from lantern.tests.support import engine, rule, task
from lantern.tests.support import op, slot
from lantern.tests.support import coverage
from lantern.tests.support import domain


def shared_session():
    app = coverage({"A": "x", "B": "y", "C": "xy"}, "xy")

    def price(q):
        return Axis(q.field.role, q.question, 2 if q.field.role == "C" else 1)

    # All candidates come from one source. Rephrasing is not corroboration.
    return app.session(reader=lambda *_: Observation("known", 1, "same"), bind=price)


class JointMemoryTests(TestCase):
    def test_locally_dominated_evidence_can_alone_support_both_tasks(self):
        session = shared_session()
        x, y = task("x"), task("y")
        for q, key in ((x, "A"), (y, "B")):
            focus = session.ask(q).focus
            self.assertEqual(focus.active, (key,))
            self.assertIn("C", focus.dormant)
        saved = session.distill(max_axes=1)
        self.assertEqual((saved.status, saved.axes, saved.cost), ("ready", ("C",), 2))
        self.assertEqual(set(saved.omitted), {"A", "B"})
        self.assertTrue(saved.optimal)
        self.assertEqual(saved.without("C").lost, ("x", "y"))
        self.assertEqual(saved.replay(x).answers, {"x": 1})
        self.assertEqual(saved.replay(y).answers, {"y": 1})
        # Distillation does not evict evidence or reset the original session.
        self.assertEqual(session.distill(x, x).axes, ("A",))
        again = session.ask(y, limits=Limits(read_budget=0))
        self.assertEqual(again.spent, 0)
        self.assertEqual(session.distill().questions, (x, y))

    def test_grouped_proof_requires_both_operands_and_not_just_the_output(self):
        s = engine(rule("mid", "a", "b"), rule("x", "mid"), rule("y", "mid", "c")).session(
            {"a": 2, "b": 3, "c": 1})
        s.ask(task("x"))
        s.ask(task("y"))
        saved = s.distill()
        self.assertEqual(saved.axes, ("a", "b", "c"))
        self.assertEqual(saved.replay(task("y")).answers, {"y": 6})
        self.assertEqual(saved.without("a").lost, ("x", "y"))
        self.assertEqual(saved.without("c").lost, ("y",))
        self.assertEqual(s.distill(max_axes=2).status, "capacity")

    def test_two_always_dormant_inputs_together_replace_three_individual_choices(self):
        # The direct and decomposed measurements share a source. Each local
        # choice is strictly smaller than the pair. Neither u nor v works alone.
        direct = [rule(g, k) for g, k in zip("xyz", "abc")]
        pair = [rule(g, "u", "v", key="pair_"+g) for g in "xyz"]
        app = engine(*direct, *pair, keys=tuple("abcuv"))
        s = app.session({"a": 3, "b": 3, "c": 3, "u": 1, "v": 2})
        for goal, key in zip("xyz", "abc"):
            focus = s.ask(task(goal)).focus
            self.assertEqual(focus.active, (key,))
            self.assertTrue({"u", "v"}.issubset(focus.dormant))
        saved = s.distill(max_axes=2)
        self.assertEqual(saved.axes, ("u", "v"))
        for key in saved.axes:
            self.assertEqual(saved.without(key).lost, tuple("xyz"))
            stopped = saved.without(key, limits=Limits(route_limit=1))
            self.assertEqual((stopped.status, stopped.lost), ("route_limit", ()))
        for goal in "xyz":
            self.assertEqual(saved.replay(task(goal)).answers, {goal: 3})

    def test_extra_question_only_uses_observed_inputs_and_recomputes_the_answer(self):
        reader = Mock(side_effect=read)
        s = engine(rule("x", "a"), rule("other", "a"), rule("y", "b")).session(reader=reader)
        s.ask(task("x"))
        other = s.distill(task("other"))
        self.assertEqual(other.replay(task("other")).answers, {"other": 1})
        self.assertEqual(s.distill(task("y")).status, "needs_evidence")
        self.assertEqual(s.distill().questions, (task("x"),))
        reader.assert_called_once()

    def test_optional_independence_survives_and_differs_from_losing_the_value(self):
        valid = Mock(return_value=True)
        s = engine(rule("x", "a", key="one"), rule("x", "b", key="two", verify=valid),
                   rule("y", "a")).session(reader=read)
        t = task("x", "y")
        s.ask(t)
        self.assertEqual(s.distill(max_axes=1).status, "capacity")
        saved = s.distill()
        self.assertEqual(saved.confirmed, (("x",),))
        effect = saved.without("a")
        self.assertEqual((effect.lost, effect.unconfirmed), (("y",), ("x",)))
        self.assertEqual(saved.without("b").lost, ())
        valid.return_value = False
        self.assertEqual(s.distill().status, "needs_confirmation")
        result = saved.replay(t)
        self.assertEqual((result.status, result.answers, result.memory), ("needs_confirmation", {}, None))

    def test_fresh_questions_may_expose_a_conflict_between_separately_held_readings(self):
        app = coverage({"left": "xz", "right": "yz"}, "xyz")
        s = app.session(reader=lambda t, a: Observation("known", 1 if a.key == "left" else 2, a.key),
                        bind=bind)
        s.ask(task("x"))
        s.ask(task("y"))
        failed = s.distill(task("z"))
        self.assertEqual((failed.status, failed.axes), ("conflict", ()))
        with self.assertRaises(ValueError):
            failed.replay(task("z"))
        self.assertEqual(s.distill().status, "ready")

    def test_approved_reserve_enabled_in_an_earlier_turn_is_recompiled(self):
        app = domain({"a": slot("raw")}, [], reserve=[op("make", ("raw",), "answer")])
        s = app.session({"a": 4})
        self.assertEqual(s.ask(task("x")).result.answers["x"], 4)
        saved = s.distill()
        self.assertEqual(saved.replay(task("x")).answers, {"x": 4})
        self.assertFalse(app.rules)

    def test_disjoint_and_overlapping_proofs_match_exhaustive_raw_subsets(self):
        # Each symbolic observation may answer x, y, or both. Where two
        # distinct sources exist both must survive even without task.confirm.
        keys = "abc"
        costs = dict(a=3, b=2, c=1)
        subsets = [s for n in range(4) for s in combinations(keys, n)]
        for groups in product(("x", "y", "xy"), repeat=3):
            if set("".join(groups)) != set("xy"):
                continue
            groups = dict(zip(keys, groups))
            ops = [rule(g, k, key=g+k) for k in keys for g in groups[k]]
            app = Lantern([Axis(k, k, costs[k]) for k in keys], ops, version="test")
            for sources in ("111", "112", "123"):
                ids = dict(zip(keys, sources))
                s = app.session(reader=lambda t, a: Observation("known", 1, ids[a.key]))
                for goal in "xy":
                    s.ask(task(goal))

                def support(subset, goal):
                    return min(2, len({ids[k] for k in subset if goal in groups[k]}))

                best = min((len(sub), sum(costs[k] for k in sub)) for sub in subsets
                           if all(support(sub, g) == support(keys, g) for g in "xy"))
                saved = s.distill()
                self.assertTrue(saved.optimal)
                self.assertEqual((len(saved.axes), saved.cost), best, (groups, sources))


class MemoryBoundaries(TestCase):
    def test_empty_and_rejected_inputs(self):
        s = shared_session()
        self.assertEqual(s.distill().status, "empty")
        for value in (-1, True, 1.5):
            with self.assertRaises(ValueError):
                s.distill(max_axes=value)
        with self.assertRaises(TypeError):
            s.distill("x")
        with self.assertRaises(TypeError):
            s.distill(limits={})

    def test_a_merged_domain_may_exceed_the_registered_rule_limit(self):
        app = domain({"a": slot("raw")}, [op("one", ("A",), "x"), op("two", ("B",), "y")],
                     {g: slot(g) for g in "xy"}, max_rules=1)
        s = app.session(reader=read, bind=bind)
        for goal in "xy":
            self.assertEqual(s.ask(task(goal)).stop, "resolved")
        self.assertEqual(s.distill().status, "rule_limit")

    def test_replay_rejects_a_type_change_even_when_values_compare_equal(self):
        change = Mock(return_value=False)
        s = engine(rule("x", "a", derive=change, verify=lambda *_: True)).session(reader=read)
        s.ask(task("x"))
        change.side_effect = [False, 0]
        self.assertEqual(s.distill().status, "replay_failed")

    def test_replay_is_standalone_private_and_limited_to_the_reviewed_scope(self):
        t = task("x")
        reader = Mock(return_value=Observation("known", 782163, "private-source", "private-quote"))
        s = engine(rule("x", "a"), rule("y", "a")).session(reader=reader)
        s.ask(t)
        reader.side_effect = AssertionError("external read")
        saved = s.distill()
        for other in (replace(t, revision="2"), replace(t, subject="another")):
            with self.assertRaises(ValueError):
                s.distill(other)
        for other in (replace(t, revision="2"), task("y"), replace(t, confirm=("x",))):
            with self.assertRaises(ValueError):
                saved.replay(other)
        with self.assertRaises(ValueError):
            saved.without("b")
        del s
        self.assertEqual(saved.replay(t).answers, {"x": 782163})
        self.assertEqual(saved.replay(t).spent, 0)
        reader.assert_called_once()
        exported = json.dumps(saved.to_dict()) + repr(saved)
        for value in ("private-", "782163"):
            self.assertNotIn(value, exported)

    def test_search_truncation_is_not_a_claim_of_impossibility(self):
        s = shared_session()
        s.ask(task("x"))
        s.ask(task("y"))
        short = Limits(search_limit=1)
        retry = s.distill(max_axes=1, limits=short)
        self.assertEqual((retry.status, retry.optimal, retry.evaluated), ("search_limit", False, 1))
        feasible = s.distill(limits=short)
        self.assertEqual((feasible.status, feasible.optimal), ("ready", False))
        self.assertEqual(feasible.replay(task("x")).answers, {"x": 1})
        self.assertEqual(s.distill(max_axes=0).status, "capacity")
        self.assertEqual(s.distill(max_axes=1).status, "ready")

    def test_budget_shared_by_all_questions_and_replays(self):
        s = engine(rule("x", "a"), rule("y", "a")).session(reader=read)
        s.ask(task("x"))
        s.ask(task("y"))
        for n in range(4):
            out = s.distill(limits=Limits(checks=n))
            self.assertEqual((out.status, out.checks, out.axes), ("check_limit", n, ()))
        saved = s.distill(limits=Limits(checks=4))
        self.assertEqual((saved.status, saved.checks), ("ready", 4))
        self.assertEqual(saved.replay(task("x"), limits=Limits(checks=0)).status, "check_limit")
        self.assertEqual(s.distill(limits=Limits(route_limit=1)).status, "route_limit")

    def test_unknown_never_becomes_an_observation_or_a_proof(self):
        s = engine(rule("x", "a"), rule("y", "b")).session(
            reader=lambda t, a: Observation("unknown") if a.key == "b" else read(t, a))
        s.ask(task("x"))
        s.ask(task("y"))
        self.assertEqual(s.distill().axes, ("a",))
        self.assertEqual(s.distill(task("y")).status, "needs_evidence")

    def test_reentrant_distillation_is_refused(self):
        def derive(_):
            with self.assertRaises(RuntimeError):
                s.distill()
            return 1

        s = engine(rule("x", "a", derive=derive, verify=lambda *_: True)).session(reader=read)
        s.ask(task("x"))
        self.assertEqual(s.distill().status, "ready")

    def test_replay_mismatch_rolls_back(self):
        change = Mock(return_value=1)
        s = engine(rule("x", "a", derive=change, verify=lambda *_: True)).session(reader=read)
        s.ask(task("x"))
        # Change after the full review but before the independent replay.
        change.side_effect = [1, 2]
        failed = s.distill()
        self.assertEqual((failed.status, failed.axes), ("replay_failed", ()))


class DistillationExperiment(TestCase):
    def test_minimum_depends_on_the_question_about_the_receipt(self):
        report = distill_questions()
        self.assertEqual(set(report["joint"]["axes"]), {"scan", "boxes", "rows"})
        self.assertEqual(report["joint"]["omitted"], ["receipt"])
        self.assertEqual(report["answers"], [{"books": 132, "pages": 3}, {"scanned": 132}])
        self.assertEqual(len(report["with_receipt"]["axes"]), 4)
        self.assertEqual(report["limit_three"], "capacity")
        effects = {r["axis"]: r for r in report["without"]}
        self.assertEqual(effects["scan"]["unconfirmed"], ["books"])
        self.assertEqual(effects["boxes"]["lost"], ["pages"])
        self.assertEqual(effects["rows"]["unconfirmed"], [])
        self.assertEqual(report["received"][1], 120)
        self.assertEqual(report["revised_status"], "conflict")

    def test_revision_changes_only_the_desk_and_cannot_reuse_the_old_snapshot(self):
        client = Mock(last_total_tokens=1, return_value=dict(
            axis="receipt", status="known", source="desk", value="120",
            quote="R17 计划 144 册，实际签收 120 册。"))
        report = distill_questions(Session(client, max_calls=1))
        client.assert_called_once()
        self.assertEqual(client.call_args.args[0]["documents"], {"desk": REVISED_DESK})
        self.assertTrue(report["revision_blocked"])
        self.assertEqual((report["revised_status"], report["revised_answers"], report["cleared"]),
                         ("conflict", None, "empty"))
