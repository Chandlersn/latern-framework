"""Proof selection with explicit, independently replayed premise requirements."""

from dataclasses import replace
from itertools import combinations, product
import json
import re
from unittest import TestCase
from unittest.mock import Mock

from lantern import Premise, PremiseRequirement
from lantern.framework import Axis, Lantern, Limits, Observation, Task
from lantern.examples.premise_demo import build, compare_preservation, reader_for




from lantern.tests.support import BASIS, CHECK, CONFIRM, PACK, bind, domain, engine, guarded, method, op, read, slot, step, supplied, task, three

class PreservationTests(TestCase):
    def setUp(self):
        self.app, self.t = build()
        self.req = replace(CHECK, goal="books", premise=replace(PACK, scope=self.t.subject))
        self.roots = {"desk_a": "first", "desk_b": "second", "inventory_c": "third"}
        self.keep = replace(self.t, preserve=(self.req,), origins=self.roots)

    def test_default_is_unchanged_and_prices_are_on_the_same_evidence(self):
        reader = Mock(wraps=reader_for(132))
        out = self.app.evolve(self.keep, strategy="minimal", reader=reader)
        comparison = out.preservation
        self.assertTrue(comparison.optimal and comparison.baseline_optimal)
        self.assertEqual((comparison.baseline_axes, comparison.baseline_cost), (("a", "b"), 2))
        self.assertEqual((comparison.axes, comparison.cost), (("a", "c"), 3))
        self.assertEqual(out.reduction.plan.axes, out.comparison.point_for(0).retained)
        self.assertEqual((out.spent, reader.call_count), (4, 3))
        self.assertTrue(out.diagnose(self.req.premise).after["books"].cross_check)
        self.assertEqual(out.result.answers, {"books": 132})
        self.assertNotIn("inventory_c", json.dumps(out.to_dict()))
        old = self.app.evolve(self.t, strategy="minimal", reader=reader_for(132))
        self.assertEqual(old.reduction.plan.axes, ("a", "b"))
        self.assertNotIn("preservation", old.reduction.to_dict())
        self.assertNotIn("preserve", old.reduction.plan.to_dict()["task"])

    def test_requirements_are_validated_before_reading_and_immutable(self):
        self.roots.clear()
        self.assertEqual(self.keep.origins["desk_a"], ("first",))
        self.assertEqual(replace(self.keep, preserve=[self.req, self.req]), self.keep)
        with self.assertRaises(TypeError):
            self.keep.origins["desk_a"] = "other"
        with self.assertRaises(ValueError):
            replace(CHECK, kind="arbitrary")
        with self.assertRaises(ValueError):
            replace(self.t, preserve=(CHECK,))
        with self.assertRaises(ValueError):
            replace(self.keep, preserve=(self.req, replace(self.req, premise=PACK)))
        with self.assertRaises(ValueError):
            replace(self.keep, origins={"a": "b", "b": "a"})

    def test_source_uncertainty_and_known_copies_do_not_create_a_witness(self):
        for roots, status in (({}, "unknown"), (dict.fromkeys(self.roots, "one"), "missing"),
                              ({"desk_a": "A", "desk_b": "B", "inventory_c": ("A", "B")}, "missing")):
            out = self.app.evolve(replace(self.keep, origins=roots), strategy="minimal",
                                  reader=reader_for(132))
            self.assertEqual(out.stop, "needs_premise_check")
            self.assertEqual(out.preservation.gaps[0].status, status)
            self.assertIsNone(out.reduction.plan)
            self.assertIsNone(out.comparison.selected)
            self.assertIsNone(out.follow_up)

    def test_copies_keep_premise_diagnostics_but_cannot_confirm_an_answer(self):
        copies = replace(self.keep, origins=dict.fromkeys(self.roots, "one"))
        for strategy in ("greedy", "joint", "adaptive", "minimal"):
            with self.subTest(strategy=strategy):
                out = self.app.evolve(copies, strategy=strategy, reader=reader_for(132))
                self.assertEqual(out.stop, "needs_premise_check")
                self.assertEqual(out.result.status, "needs_confirmation")
                self.assertFalse(out.result.answers)
                self.assertEqual(out.preservation.gaps[0].status, "missing")
                self.assertIsNone(out.reduction.plan)

    def test_cheaper_copies_cannot_replace_an_independent_proof(self):
        app = Lantern([Axis(k, k, cost=3 if k == "c" else 1) for k in "abc"],
                      [step("x", k, key="from_" + k, basis="count") for k in "abc"],
                      version="copies")
        question = Task("subject", ("x",), confirm=("x",),
                        origins={"a": "same", "b": "same", "c": "other"})
        short = app.simplify(question, reader=read)
        self.assertEqual(short.plan.axes, ("a", "c"))
        session = app.session(reader=read)
        session.ask(question)
        saved = session.distill(question)
        self.assertEqual((saved.status, saved.axes), ("ready", ("a", "c")))
        self.assertEqual(saved.replay(question).answers, {"x": 1})

    def test_missing_book_count_preserves_the_review_and_proposes_a_real_question(self):
        for strategy in ("greedy", "joint", "adaptive", "minimal"):
            reader = Mock(wraps=reader_for(None))
            out = self.app.evolve(self.keep, strategy=strategy, reader=reader)
            self.assertEqual(out.stop, "needs_premise_check")
            self.assertEqual(out.result.answers, {"books": 132})
            self.assertIsNone(out.reduction.plan)
            q, = out.follow_up.questions
            self.assertEqual((q.key, q.status, q.cost), ("c", "unknown", 2))
            self.assertFalse(out.follow_up.complete)
            self.assertEqual(reader.call_count, 3)

    def test_conflict_and_failed_replay_never_publish_a_choice(self):
        for params, reason in ((dict(reader=reader_for(130)), "conflict"),
                               (dict(reader=reader_for(132), limits=Limits(checks=4)), "check_limit")):
            out = self.app.evolve(self.keep, strategy="minimal", **params)
            self.assertEqual(out.stop, reason)
            self.assertIsNone(out.result)
            self.assertIsNone(out.comparison.selected)
            self.assertIsNone(out.preservation)
            self.assertFalse(out.reduction and out.reduction.plan)

    def test_same_axes_and_answer_are_insufficient_if_bypass_rule_fails_on_replay(self):
        accept = Mock(side_effect=[True, False])
        app = engine(step("x", "a", key="a1", basis="pack"),
                     step("x", "b", key="b1", basis="pack"),
                     replace(step("x", "b", key="b2", basis="count"), verify=accept),
                     keys=("a", "b"))
        short = app.simplify(guarded(task("x"), CHECK), reader=read)
        self.assertEqual(accept.call_count, 2)
        self.assertEqual(short.status, "replay_failed")
        self.assertIsNone(short.plan)
        self.assertIsNone(short.result)

    def test_requirements_can_be_independent_or_combined(self):
        app = three()
        t = Task("s", ("x",), confirm=("x",))
        for checks, axes in (((CHECK,), ("a", "b")), ((CONFIRM,), ("b", "c")),
                             ((CHECK, CONFIRM), ("a", "b", "c"))):
            out = app.evolve(guarded(t, *checks), reader=read, strategy="minimal")
            self.assertEqual(out.reduction.plan.axes, axes)
            f = out.diagnose(PACK).after["x"]
            self.assertEqual((f.cross_check, bool(f.disjoint)), (CHECK in checks, CONFIRM in checks))
            if len(axes) == 3:
                self.assertEqual((out.reduction.status, out.reduction.checks), ("unchanged", 3))

    def test_three_overlapping_premises_may_require_every_path(self):
        bases = ("pq", "qr", "pr")
        app = engine(*(step("x", k, key="x"+k, basis=b) for k, b in zip("abc", bases)))
        checks = tuple(PremiseRequirement("x", Premise(key, key, tuple(b for b in bases if key in b),
                                                       tuple(b for b in bases if key not in b)))
                       for key in "pqr")
        t = guarded(task("x"), *checks)
        short = app.simplify(t, reader=read)
        self.assertTrue(short.plan.optimal)
        self.assertEqual(short.plan.axes, ("a", "b", "c"))
        for check in checks:
            self.assertTrue(short.diagnose(check.premise).after["x"].cross_check)
        s = app.session(reader=read)
        s.ask(t)
        self.assertEqual(s.distill(max_axes=2).status, "capacity")
        self.assertEqual(s.distill().axes, short.plan.axes)

    def test_reconfirming_an_upstream_goal_makes_a_downstream_bypass_usable(self):
        app = engine(step("x", "a", key="xa", basis="pack"),
                     step("x", "b", key="xb", basis="count"),
                     step("x", "c", key="xc", basis="count"),
                     step("y", "x", key="yx", basis="count"),
                     step("y", "d", key="yd", basis="pack"), keys=tuple("abcd"))
        t = guarded(Task("s", ("y", "x"), confirm=("x",)), replace(CHECK, goal="y"))
        short = app.simplify(t, reader=read)
        # Either a via x or d directly supplies the dependent side. Both b
        # and c are indispensable for x to unlock y after pack is withdrawn.
        self.assertIn(short.plan.axes, (("a", "b", "c"), ("b", "c", "d")))
        self.assertEqual(short.diagnose(PACK).after["x"].status, "satisfied")
        self.assertTrue(short.diagnose(PACK).after["y"].cross_check)

    def test_one_comparison_may_retain_more_but_does_not_claim_optimality(self):
        limits = Limits(search_limit=1)
        out = self.app.evolve(self.keep, reader=reader_for(132), strategy="minimal", limits=limits)
        self.assertEqual(out.stop, "resolved")
        self.assertEqual(out.comparison.status, "search_limit")
        self.assertFalse(out.comparison.optimal or out.reduction.plan.optimal)
        self.assertLessEqual(out.preservation.evaluated, 1)
        self.assertTrue(out.diagnose(self.req.premise).after["books"].cross_check)
        s = self.app.session(reader=reader_for(132))
        s.ask(self.keep)
        self.assertEqual(s.distill(max_axes=2, limits=limits).status, "search_limit")

    def test_an_eligible_extension_can_beat_an_already_answered_baseline(self):
        app = domain({k: slot(k) for k in "ab"}, [method("a"), method("b")],
                     reserve=[method("u", basis="count")])
        out = app.evolve(guarded(task("x"), CHECK), strategy="minimal", bind=bind, reader=read)
        self.assertEqual(out.comparison.selected, 1)
        self.assertEqual(out.comparison.point_for(0).retained, ("a", "u"))
        self.assertEqual(out.reduction.plan.axes, ("a", "u"))
        self.assertIsNone(out.history[0].retained)

    def test_unselected_extension_retains_the_missing_witness_question(self):
        app = domain({k: slot(k) for k in "ab"}, [method("a"), method("b")],
                     reserve=[method("u", basis="count")])

        def reader(t, a):
            return Observation("unknown") if a.key == "u" else read(t, a)

        out = app.evolve(guarded(task("x"), CHECK), strategy="minimal", bind=bind, reader=reader)
        self.assertEqual((out.stop, out.history[1].decision), ("needs_premise_check", "unused"))
        self.assertEqual(out.follow_up.trial, 1)
        self.assertEqual(out.follow_up.questions[0].key, "u")
        self.assertIsNone(out.comparison.selected)
        self.assertNotIn("u", out.app.axes)

    def test_unknown_source_is_uncertain_for_explicit_confirmation_without_task_confirm(self):
        t = replace(task("x"), preserve=(CONFIRM,))
        short = three().simplify(t, reader=read)
        self.assertEqual(short.preservation.gaps[0].status, "unknown")
        self.assertIsNone(short.plan)

    def test_missing_reading_remains_unknown_when_distilling_a_different_question(self):
        s = self.app.session(reader=reader_for(None))
        s.ask(self.t)
        saved = s.distill(self.keep)
        self.assertEqual(saved.status, "needs_premise_check")
        self.assertEqual(saved.preservation.gaps[0].questions[0].status, "unknown")

    def test_an_ineligible_version_can_still_reveal_a_conflict(self):
        app = domain({k: slot(k) for k in "ab"}, [method("a"), method("b", basis="count")],
                     reserve=[method("u")])
        out = app.evolve(guarded(task("x"), CHECK), strategy="minimal", bind=bind,
                         reader=lambda _, a: supplied(2 if a.key == "u" else 1, a.key))
        self.assertEqual((out.stop, out.result), ("conflict", None))
        self.assertIsNone(out.comparison.selected)

    def test_coverage_floor_includes_versions_that_do_not_meet_the_requirement(self):
        app = domain({k: slot(k) for k in "ab"},
                     [method("a", "x"), method("b", "x"), method("u", "x", "count"), method("v", "y")],
                     {g: slot(g) for g in "xy"})
        for protected, loss, expected in (((), 0, None), ((), 1, ("x",)), (("y",), 2, None)):
            t = guarded(Task("s", ("x", "y"), protected=protected), CHECK)
            out = app.evolve(t, strategy="minimal", max_new_axes=1, answer_loss=loss,
                             reader=read, bind=bind)
            point = out.comparison.point_for(loss)
            self.assertEqual(point.answered if point else None, expected)
            self.assertIsNone(out.comparison.point_for(0))
            if point:
                self.assertEqual(out.stop, "within_loss")
            else:
                self.assertIsNone(out.comparison.selected)
                self.assertIsNone(out.reduction.plan)

    def test_session_awakens_the_witness_and_distillation_cannot_silently_drop_it(self):
        reader = Mock(wraps=reader_for(132))
        session = self.app.session(reader=reader)
        self.assertEqual(session.ask(self.t).focus.dormant, ("c",))
        out = session.ask(self.keep, limits=Limits(read_budget=0))
        self.assertEqual(out.focus.awakened, ("c",))
        self.assertEqual(out.focus.slept, ("b",))
        self.assertEqual(out.spent, 0)
        saved = session.distill()
        self.assertEqual(saved.axes, ("a", "c"))
        self.assertEqual(saved.preservation.baseline_cost, 2)
        for q in (self.t, self.keep):
            self.assertEqual(saved.replay(q).answers, {"books": 132})
        self.assertEqual(saved.without("c").premise_gaps[0].kind, "cross_check")
        self.assertEqual(reader.call_count, 3)
        self.assertNotIn("inventory_c", json.dumps(saved.to_dict()))

    def test_multi_question_search_reconsiders_which_pair_to_keep(self):
        app = engine(step("x", "a", key="xa", basis="pack"),
                     step("x", "b", key="xb", basis="pack"),
                     step("x", "c", key="xc", basis="count"), step("y", "b"))
        s = app.session(reader=read)
        x, y = guarded(task("x"), CHECK), task("y")
        self.assertEqual(s.ask(x).focus.active, ("a", "c"))
        s.ask(y)
        saved = s.distill(max_axes=2)
        self.assertEqual(saved.axes, ("b", "c"))
        self.assertEqual(saved.replay(x).answers, {"x": 1})
        self.assertEqual(saved.replay(y).answers, {"y": 1})
        self.assertEqual(s.distill(x).axes, ("a", "c"))

    def test_a_gap_does_not_evict_session_evidence_or_publish_a_memory(self):
        s = self.app.session(reader=reader_for(132))
        s.ask(self.keep)
        extra = replace(self.keep, preserve=(replace(self.req, kind="confirmation"),))
        self.assertEqual(s.ask(extra).stop, "needs_premise_check")
        missing = s.distill(extra)
        self.assertEqual(missing.status, "needs_premise_check")
        self.assertFalse(missing.axes)
        self.assertEqual(missing.preservation.gaps[0].kind, "confirmation")
        self.assertEqual(s.distill().axes, ("a", "c"))

    def test_replay_checks_the_witness_even_when_other_rules_confirm_the_same_answer(self):
        valid = Mock(return_value=True)
        app = engine(step("x", "a", key="a1", basis="pack"),
                     step("x", "b", key="b1", basis="pack"),
                     replace(step("x", "b", key="b2", basis="count"), verify=valid))
        s = app.session(reader=read)
        t = guarded(task("x"), CHECK)
        s.ask(t)
        saved = s.distill()
        valid.return_value = False
        result = saved.replay(t)
        self.assertEqual((result.status, result.answers, result.memory), ("needs_premise_check", {}, None))
        valid.side_effect = [True, False]
        self.assertEqual(s.distill().status, "replay_failed")

    def test_changed_material_is_hidden_only_in_the_restricted_visibility_control(self):
        def extract(request):
            source, quote = next(iter(request["documents"].items()))
            return dict(axis=request["axis"], value=re.search(r"\d+", quote)[0], status="known",
                        source=source, quote=quote)

        client = Mock(side_effect=extract, last_total_tokens=12)
        actual = compare_preservation(client)
        self.assertEqual((client.call_count, actual["requests"]), (5, 5))
        self.assertEqual(actual["plans"], compare_preservation()["plans"])
        self.assertEqual(actual["revisions"]["recount"],
                         {"default": "resolved", "cross_check": "conflict", "full": "conflict"})
        self.assertEqual(actual["revisions"]["boxes"],
                         {"default": "conflict", "cross_check": "resolved", "full": "conflict"})
        client.side_effect = lambda r: dict(extract(r), quote="未引用的内容")
        with self.assertRaises(ValueError):
            compare_preservation(client)
        self.assertEqual(client.call_count, 6)

    def test_exhaustive_reference_compares_all_subsets_including_shared_origins(self):
        keys = "abcd"
        costs = dict(a=4, b=1, c=3, d=2)
        subsets = [s for n in range(5) for s in combinations(keys, n)]
        for roles in product(("pack", "count"), repeat=4):
            basis = dict(zip(keys, roles))
            app = Lantern([Axis(k, k, costs[k]) for k in keys],
                          [step("x", k, key="x"+k, basis=basis[k]) for k in keys], version="v")
            for originals in ("ABCD", "AABB", "ABBA"):
                roots = dict(zip(keys, originals))
                for checks in ((CHECK,), (CONFIRM,), (CHECK, CONFIRM)):
                    t = replace(task("x"), preserve=checks, origins=roots)
                    short = app.simplify(t, reader=read)
                    feasible = []
                    for keep in subsets:
                        pairs = [(i, j) for i, j in combinations(keep, 2) if roots[i] != roots[j]]
                        if CHECK in checks and not any(basis[i] != basis[j] for i, j in pairs):
                            continue
                        if CONFIRM in checks and not any(basis[i] == basis[j] == "count" for i, j in pairs):
                            continue
                        feasible.append((len(keep), sum(costs[k] for k in keep)))
                    if feasible:
                        self.assertTrue(short.plan.optimal)
                        self.assertEqual((len(short.plan.axes), short.plan.cost), min(feasible))
                    else:
                        self.assertEqual(short.status, "needs_premise_check")
