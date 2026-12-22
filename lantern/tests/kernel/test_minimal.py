"""Goal coverage versus the actual observations needed to justify it."""

from dataclasses import replace
from itertools import combinations, product
import json
from unittest import TestCase
from unittest.mock import Mock

from lantern.studies.agnes_experiment import SPLIT_SEAL, Session, minimal_questions
from lantern.framework import Axis, Lantern, Limits, Observation
from lantern.tests.support import bind, read
from lantern.tests.support import task
from lantern.tests.support import op, slot, supplied
from lantern.tests.support import domain


def solved():
    return domain({k: slot(k) for k in "abc"},
                  [op("sum", ("a", "b"), "x"), op("copy", ("c",), "y")],
                  {"x": slot("x"), "y": slot("y")},
                  reserve=[op("total", ("c",), "x")])


def same_source(_, axis):
    return supplied(1 if axis.key in ("a", "b", "c") else 2, "record")


class ReplacementTests(TestCase):
    def test_complete_answer_can_be_replaced_without_another_read(self):
        app, t = solved(), task("x", "y")
        values = {"a": 1, "b": 2, "c": 3}
        for mode in ("greedy", "joint", "adaptive"):
            usual = app.evolve(t, values, strategy=mode, simplify=True)
            self.assertEqual((len(usual.history), usual.reduction.plan.axes), (1, ("a", "b", "c")))
        out = app.evolve(t, values, strategy="minimal", max_new_axes=0, reader=self.fail)
        self.assertEqual((out.stop, out.spent, out.result.answers), ("resolved", 3, {"x": 3, "y": 3}))
        self.assertEqual(out.reduction.result.answers, out.result.answers)
        self.assertEqual(out.history[0].retained, ("a", "b", "c"))
        self.assertEqual(out.history[1].gained, ())
        self.assertEqual(out.history[1].decision, "accepted")
        self.assertEqual(out.history[1].retained, ("c",))
        point = out.comparison.point_for(0)
        self.assertEqual((point.activate, point.added, point.retained_cost), (("total",), (), 1))
        self.assertEqual(point.retained, out.reduction.plan.axes)
        self.assertEqual(out.comparison.selected_path, (1,))
        self.assertTrue(out.comparison.optimal)
        self.assertIs(out.reduction.restore(), out.app)
        self.assertEqual(len(app.domain.reserve), 1)
        self.assertEqual(json.loads(json.dumps(out.to_dict()))["history"][1]["retained"], ["c"])

    def test_pair_can_help_even_when_neither_replacement_alone_improves_anything(self):
        app = domain({k: slot(k) for k in "abc"},
                     [op("old"+g, ("a", "b"), g) for g in "xy"],
                     {g: slot(g) for g in "xy"},
                     reserve=[op("new"+g, ("c",), g) for g in "xy"])
        out = app.evolve(task("x", "y"), {"a": 1, "b": 2, "c": 3}, strategy="minimal")
        self.assertEqual(out.comparison.attempted, 3)
        self.assertEqual(out.reduction.plan.axes, ("c",))
        self.assertEqual(len(out.history[out.comparison.selected].hypotheses), 2)
        others = [t.retained for t in out.history if t.decision == "alternative"]
        self.assertEqual(others, [("a", "b"), ("a", "b")])

    def test_one_trial_can_replace_both_proofs_together(self):
        app = domain({k: slot(k) for k in "abc"},
                     [op("old"+g, ("a", "b"), g) for g in "xy"],
                     {g: slot(g) for g in "xy"},
                     reserve=[op("new"+g, ("c",), g) for g in "xy"])
        out = app.evolve(task("x", "y"), {"a": 1, "b": 2, "c": 3}, strategy="minimal",
                         max_trials=1, max_new_axes=0, reader=self.fail, bind=self.fail)
        self.assertEqual(out.reduction.plan.axes, ("c",))
        self.assertEqual(out.reduction.result.answers, {"x": 3, "y": 3})
        self.assertEqual((out.spent, out.comparison.attempted), (3, 1))
        self.assertEqual({h.goal for h in out.history[1].hypotheses}, {"x", "y"})
        self.assertEqual((out.comparison.status, out.comparison.optimal), ("trial_limit", False))

    def test_longer_route_can_share_all_the_inputs_of_an_unchanged_goal(self):
        # For x, the one-input route looks shortest. But y already needs c,d.
        app = domain({k: slot(k) for k in "abcde"},
                     [op("old", ("a", "b"), "x"), op("keep", ("c", "d"), "y")],
                     {g: slot(g) for g in "xy"},
                     reserve=[op("alone", ("e",), "x"), op("shared", ("c", "d"), "x")])
        facts = dict(a=1, b=2, c=2, d=1, e=3)
        out = app.evolve(task("x", "y"), facts, strategy="minimal", max_trials=1)
        self.assertEqual(out.history[1].hypothesis.activate, ("shared",))
        self.assertEqual(out.reduction.plan.axes, ("c", "d"))
        self.assertEqual(out.spent, 4)

    def test_joint_estimate_can_reuse_a_non_selected_baseline_proof(self):
        # x has two supported proofs from one source. The first is shorter,
        # but only the second shares all its observations with the new y.
        app = domain({k: slot(k) for k in "abcdef"},
                     [op("first", ("a",), "x"), op("other", ("b", "c"), "x"),
                      op("old", ("d", "e", "f"), "y")],
                     {g: slot(g) for g in "xy"},
                     reserve=[op("alone", ("d", "e"), "y"), op("reuse", ("b", "c"), "y")])
        values = dict(a=3, b=1, c=2, d=2, e=1, f=0)
        out = app.evolve(task("x", "y"), reader=lambda _, a: supplied(values[a.key], "doc"),
                         strategy="minimal", max_trials=1)
        self.assertEqual(out.history[0].retained, ("a", "d", "e", "f"))
        self.assertEqual(out.history[1].hypothesis.activate, ("reuse",))
        self.assertEqual(out.reduction.plan.axes, ("b", "c"))

    def test_equal_sizes_use_registered_costs_without_binding_unused_requests(self):
        base = domain({k: slot(k) for k in "abcd"}, [op("old", ("a", "b"), "answer")],
                      reserve=[op(k, (k,), "answer") for k in ("c", "d", "u")])
        d = base.domain
        app = Lantern.from_types([Axis(k, k, 3 if k == "c" else 1) for k in base.axes],
                                 d.fields, d.operators, d.targets, reserve=d.reserve, version="priced")
        out = app.evolve(task("x"), dict(a=1, b=2, c=3, d=3), strategy="minimal",
                         max_trials=1, reader=self.fail, bind=self.fail)
        self.assertEqual(out.reduction.plan.axes, ("d",))
        self.assertEqual(out.spent, 3)

    def test_new_input_can_shorten_a_proof_and_is_charged_even_if_unused_later(self):
        app = domain({k: slot(k) for k in "abc"},
                     [op("long", ("a", "b"), "answer"), op("short", ("u",), "answer")])
        reader = Mock(side_effect=same_source)
        out = app.evolve(task("x"), strategy="minimal", reader=reader, bind=bind)
        self.assertEqual((out.spent, reader.call_count), (3, 3))
        self.assertEqual(out.comparison.observed, ("u",))
        self.assertEqual(out.history[1].reused, ("a", "b"))
        self.assertEqual(out.reduction.plan.axes, ("u",))
        self.assertEqual(out.comparison.point_for(0).added, ("u",))
        self.assertNotIn("record", json.dumps(out.to_dict()))

    def test_fewer_additions_can_still_need_a_larger_proof(self):
        app = domain({k: slot(k) for k in "ab"},
                     [op("one", ("a", "b", "u"), "answer"), op("two", ("v", "w"), "answer")])
        # 1+1+2 and 2+2 both yield 4.
        opts = dict(bind=bind, reader=same_source, max_new_axes=2)
        joint = app.evolve(task("x"), strategy="joint", simplify=True, **opts)
        out = app.evolve(task("x"), strategy="minimal", **opts)
        self.assertEqual(joint.reduction.plan.axes, ("a", "b", "u"))
        self.assertEqual(out.reduction.plan.axes, ("v", "w"))
        self.assertEqual(out.result.answers, joint.result.answers)
        self.assertEqual(out.comparison.point_for(0).added, ("v", "w"))
        one = app.evolve(task("x"), strategy="minimal", max_trials=1, **opts)
        self.assertEqual(one.reduction.plan.axes, ("v", "w"))
        self.assertFalse(one.comparison.optimal)

    def test_equal_size_prefers_lower_retained_cost_then_avoids_changes(self):
        app = domain({"a": slot("raw")}, [op("direct", ("raw",), "answer"),
                                          op("replacement", ("new",), "answer")])
        for cost, trial in ((1, 0), (3, 1)):
            d = app.domain
            priced = Lantern.from_types([Axis("a", "read", cost)], d.fields, d.operators,
                                        d.targets, version="v")
            out = priced.evolve(task("x"), strategy="minimal", bind=bind,
                                reader=lambda *_: supplied(1, "same"))
            self.assertEqual(out.comparison.selected, trial)
            self.assertEqual(out.comparison.point_for(0).retained_cost, 1)
            self.assertEqual(out.spent, cost+1)

    def test_loss_previews_use_retained_axes_and_respect_protected_goals(self):
        app = domain({"a": slot("a")}, [op("two", ("a", "u"), "x"), op("one", ("v",), "y")],
                     {g: slot(g) for g in "xy"})
        t = replace(task("x", "y"), protected=("y",))
        out = app.evolve(t, strategy="minimal", bind=bind, reader=read, answer_loss=1)
        self.assertEqual((out.stop, out.result.answers), ("within_loss", {"y": 1}))
        self.assertCountEqual(out.comparison.point_for(0).retained, ("a", "u", "v"))
        self.assertEqual(out.comparison.point_for(9).retained, ("v",))
        self.assertIsNone(out.reduction)

    def test_independent_reference_enumerates_raw_subsets_including_existing_axes(self):
        # New u and v can replace any nonempty subset of three original sums.
        masks = [set(s) for n in range(1, 4) for s in combinations("xyz", n)]
        pairs = dict(x="ab", y="bc", z="ac")
        subsets = [set(s) for n in range(6) for s in combinations("abcuv", n)]
        for left, right in product(masks, repeat=2):
            methods = [op(g, pair, g) for g, pair in pairs.items()]
            methods.extend(op(k+g, (k,), g) for k, mask in (("u", left), ("v", right))
                           for g in "xyz" if g in mask)
            app = domain({k: slot(k) for k in "abc"}, methods, {g: slot(g) for g in "xyz"})
            for cap in (1, 2):
                best = min(len(keys) for keys in subsets if len(keys & set("uv")) <= cap and
                           all(set(pair) <= keys or ("u" in keys and g in left)
                               or ("v" in keys and g in right) for g, pair in pairs.items()))
                for trials in (1, 3):
                    out = app.evolve(task(*"xyz"), strategy="minimal", max_new_axes=cap,
                                     reader=same_source, bind=bind, max_trials=trials)
                    self.assertEqual(out.comparison.optimal, trials == 3)
                    self.assertEqual(len(out.reduction.plan.axes), best, (left, right, cap, trials))
                    self.assertEqual(out.comparison.point_for(0).retained, out.reduction.plan.axes)


class Boundaries(TestCase):
    def test_previously_blocked_operator_is_rechecked_on_different_input(self):
        app = domain({k: slot(k) for k in "abcd"},
                     [op("old", ("a", "b"), "answer"),
                      op("conditional", ("c",), "answer", check=lambda vs, y: vs[0] > 1)],
                     reserve=[op("convert", ("d",), "c")])
        for value, stop in ((3, "resolved"), (4, "conflict")):
            out = app.evolve(task("x"), dict(a=1, b=2, c=1, d=value), strategy="minimal")
            self.assertEqual((out.stop, out.comparison.attempted), (stop, 1))
            if stop == "resolved":
                self.assertEqual(out.reduction.plan.axes, ("d",))
            else:
                self.assertIsNone(out.result)
                self.assertIsNone(out.comparison.selected)

    def test_same_origin_paths_cannot_confirm_but_a_new_source_can(self):
        app = domain({"a": slot("a"), "b": slot("b")},
                     [op(k, (k,), "answer") for k in ("a", "b", "third")])
        t = replace(task("x"), confirm=("x",))
        for source, status in (("record", "no_gain"), ("independent", "resolved")):
            def reader(_, axis):
                return supplied(1, source if axis.key == "third" else "record")
            out = app.evolve(t, reader=reader, bind=bind, strategy="minimal")
            self.assertEqual(out.stop, status)
            if status == "resolved":
                self.assertEqual(out.reduction.plan.confirmed, ("x",))
                self.assertIn("third", out.reduction.plan.axes)
            else:
                self.assertFalse(out.result.answers)

    def test_optional_corroboration_cannot_be_collapsed_to_a_single_total(self):
        app = domain({"a": slot("a"), "b": slot("b"), "c": slot("c")},
                     [op("sum", ("a", "b"), "answer"), op("one", ("c",), "answer"),
                      op("other", ("u",), "answer")])
        out = app.evolve(task("x"), strategy="minimal", bind=bind, reader=lambda _, a:
                         supplied(1 if a.key in "ab" else 2, a.key))
        self.assertEqual(out.history[0].retained, ("a", "b", "c"))
        self.assertEqual(out.reduction.plan.axes, ("c", "u"))
        self.assertEqual(out.reduction.plan.confirmed, ("x",))

    def test_contradiction_after_a_valid_replacement_withdraws_all_candidates(self):
        app = domain({"a": slot("a"), "b": slot("b")},
                     [op("sum", ("a", "b"), "answer"), op("u", ("u",), "answer"),
                      op("v", ("v",), "answer")])
        for observation, reason in ((supplied(3, "record"), "conflict"),
                                    (Observation("outside", source="record"), "outside")):
            out = app.evolve(task("x"), {"a": 1, "b": 1}, strategy="minimal",
                             reader=lambda _, a: observation if a.key == "v" else supplied(2, "subject"),
                             bind=bind, max_new_axes=1)
            self.assertEqual((out.stop, out.result, out.reduction), (reason, None, None))
            self.assertIs(out.app, app)
            self.assertIsNone(out.comparison.selected)
            self.assertNotIn("accepted", [t.decision for t in out.history])

    def test_declined_missing_and_unaffordable_replacements_never_override_the_baseline(self):
        app = domain({"a": slot("a"), "b": slot("b")},
                     [op("sum", ("a", "b"), "answer"), op("one", ("u",), "answer")])
        for opts, expected in (({"max_trials": 0}, "trial_limit"),
                               ({"limits": Limits(read_budget=2)}, "read_limit"),
                               ({"max_new_axes": 0}, "complete"),
                               ({"reader": lambda *_: Observation("unknown")}, "complete")):
            out = app.evolve(task("x"), {"a": 1, "b": 1}, strategy="minimal", bind=bind, **opts)
            self.assertEqual((out.stop, out.comparison.status), ("resolved", expected))
            self.assertIs(out.app, app)
            self.assertEqual(out.reduction.plan.axes, ("a", "b"))
            self.assertEqual(out.comparison.optimal, expected == "complete")

    def test_rule_check_failure_does_not_qualify_and_replay_budget_is_shared(self):
        bad = replace(op("rejected", ("c",), "x"), verify=lambda *_: False)
        app = solved()
        d = app.domain
        invalid = Lantern.from_types(app.axes.values(), d.fields, d.operators, d.targets,
                                     reserve=[bad], version="bad")
        args = (task("x", "y"), {"a": 1, "b": 2, "c": 3})
        out = invalid.evolve(*args, strategy="minimal")
        self.assertIs(out.app, invalid)
        self.assertEqual(out.comparison.selected, 0)
        self.assertEqual(out.history[-1].decision, "unused")
        good = app.evolve(*args, strategy="minimal")
        limit = good.checks-1
        interrupted = app.evolve(*args, strategy="minimal", limits=Limits(checks=limit))
        self.assertLessEqual(interrupted.checks, limit)
        self.assertEqual((interrupted.stop, interrupted.result), ("check_limit", None))
        self.assertIsNone(interrupted.comparison.selected)

    def test_session_uses_same_selection_and_cached_evidence(self):
        sess = solved().session({"a": 1, "b": 2, "c": 3})
        t = task("x", "y")
        self.assertEqual(sess.ask(t).focus.active, ("a", "b", "c"))
        out = sess.ask(t, strategy="minimal", limits=Limits(read_budget=0))
        self.assertEqual((out.spent, out.focus.active), (0, ("c",)))
        self.assertEqual(out.focus.slept, ("a", "b"))
        self.assertEqual(sess.distill().replay(t).answers, out.result.answers)

    def test_ties_can_wake_a_prior_reading_but_do_not_discount_its_price(self):
        app = domain({k: slot(k) for k in "abs"},
                     [op("old", ("a", "b"), "x"), op("unseen", ("u",), "x"),
                      op("seen", ("v",), "x"), op("seed", ("v",), "y"), op("other", ("s",), "z")],
                     {g: slot(g) for g in "xyz"})
        for price, chosen in ((1, "v"), (4, "u")):
            def priced(q):
                return Axis(q.field.role, q.question, price if q.field.role == "v" else 1)

            sess = app.session(reader=same_source, bind=priced)
            # In the first report ask_1 is v. After switching goals it is u.
            self.assertEqual(sess.ask(task("y")).focus.active, ("v",))
            self.assertEqual(sess.ask(task("z")).focus.slept, ("v",))
            out = sess.ask(task("x"), strategy="minimal", max_trials=1)
            self.assertEqual(out.history[1].added, (chosen,))
            self.assertEqual(out.focus.active, (chosen,))
            self.assertEqual(out.focus.awakened, ("v",) if price == 1 else ())
            self.assertEqual(out.spent, 2 if price == 1 else 3)
            self.assertEqual(out.reduction.plan.cost, 1)

    def test_cached_unknown_is_not_treated_as_an_available_tie_breaker(self):
        app = domain({"a": slot("raw")}, [op("u", ("u",), "x"), op("v", ("v",), "x"),
                                          op("seed", ("u",), "y")],
                     {g: slot(g) for g in "xy"})
        sess = app.session(reader=lambda t, a: Observation("unknown") if a.key == "u" else read(t, a),
                           bind=bind)
        self.assertIsNone(sess.ask(task("y")).focus)
        out = sess.ask(task("x"), strategy="minimal", max_trials=1)
        self.assertEqual(out.result.answers, {"x": 1})
        self.assertEqual((out.focus.active, out.focus.unknown), (("v",), ("u",)))

    def test_reflection_never_invents_an_operator_and_preserves_expansion_validation(self):
        app = solved()
        t = task("x", "y")
        asked = app.reflect(t, alternatives=True)
        self.assertTrue(asked.alternatives)
        choice, = asked.hypotheses
        self.assertEqual(choice.activate, ("total",))
        forged = replace(asked, hypotheses=(replace(choice, activate=("forged",)),))
        with self.assertRaises(ValueError):
            app.expand(forged, version="v-next")
        with self.assertRaises(TypeError):
            app.reflect(t, alternatives=1)


class SealTests(TestCase):
    def test_separate_rules_share_one_extraction_and_respect_the_failed_short_form(self):
        client = Mock(last_total_tokens=1, return_value=dict(
            axis="total", status="known", source="seal", value="11",
            quote="R17 东区签收 6 箱，西区签收 5 箱，最终签收合计 11 箱。"))
        rows = minimal_questions(Session(client, max_calls=1), split_rules=True)
        client.assert_called_once()
        self.assertEqual(rows, minimal_questions(split_rules=True))
        one, full = (rows["results"][k] for k in ("one_trial", "all_trials"))
        self.assertEqual((one["attempts"], one["optimal"], one["search"]), (1, False, "trial_limit"))
        self.assertEqual((full["attempts"], full["optimal"], full["search"]), (3, True, "complete"))
        self.assertLess(one["checks"], full["checks"])
        for row in (one, full):
            self.assertCountEqual(row["first"], ("stated_pack", "stated_detail"))
            self.assertEqual(row["answers"], {"books": 132, "pages": 3})
            self.assertEqual(row["confirmed"], ("books",))
            self.assertEqual(row["spent"], 5)
            self.assertEqual(row["retained"], ("receipt", "rows", "total"))

    def test_confirming_books_unlocks_a_competitor_for_already_answered_pages(self):
        # Before the held operand fix, sum(east,west) was lost before the
        # alternative short-form calculation could reject it. Both runs stalled.
        rows = minimal_questions()
        before, after = (rows["results"][k] for k in ("adaptive", "minimal"))
        self.assertEqual((before["attempts"], after["attempts"]), (0, 1))
        self.assertEqual((before["spent"], after["spent"]), (4, 5))
        self.assertEqual((len(before["retained"]), len(after["retained"])), (4, 3))
        for row in (before, after):
            self.assertEqual(row["answers"], {"books": 132, "pages": 3})
            self.assertEqual(row["confirmed"], ("books",))
        self.assertIn("total", after["retained"])

    def test_live_path_requests_only_the_seal_and_never_guesses_missing_total(self):
        client = Mock(last_total_tokens=1, return_value=dict(
            axis="total", status="unknown", source=None, value=None, quote=None))
        report = minimal_questions(Session(client, max_calls=1))
        client.assert_called_once()
        self.assertEqual(client.call_args.args[0]["documents"], {"seal": SPLIT_SEAL})
        self.assertEqual(report["results"]["minimal"]["retained"],
                         report["results"]["adaptive"]["retained"])

    def test_spliced_quote_is_rejected(self):
        client = Mock(last_total_tokens=1, return_value=dict(
            axis="total", status="known", source="seal", quote="R17 最终签收合计 11 箱", value="11"))
        with self.assertRaises(ValueError):
            minimal_questions(Session(client, max_calls=1))
        client.assert_called_once()
