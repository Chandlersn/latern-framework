"""Question switching on one revision. No external calls or credentials."""

from dataclasses import replace
import json
from unittest import TestCase
from unittest.mock import Mock

from lantern.studies.agnes_experiment import DOCUMENTS, Session, switch_questions
from lantern.framework import Axis, Limits, Observation, Task
from lantern.tests.support import bind, read
from lantern.tests.support import engine, rule, task
from lantern.tests.support import op, slot, supplied
from lantern.tests.support import coverage
from lantern.tests.support import domain


class SwitchingTests(TestCase):
    def test_a_b_a_on_recorded_model_observations_without_fresh_reads(self):
        first, second, again = switch_questions()["turns"]
        self.assertEqual(first["answers"], {"books": 132, "pages": 3})
        self.assertEqual(again["answers"], first["answers"])
        self.assertEqual(first["focus"]["by_goal"],
                         {"books": ["receipt", "boxes"], "pages": ["boxes", "rows"]})
        self.assertEqual(first["focus"]["dormant"], ["scan"])
        self.assertEqual(second["answers"], {"scanned": 132})
        self.assertEqual(second["focus"]["awakened"], ["scan"])
        self.assertEqual(second["focus"]["reused"], ["scan"])
        self.assertEqual(second["focus"]["dormant_by_goal"], first["focus"]["by_goal"])
        self.assertEqual(again["focus"]["awakened"], first["focus"]["active"])
        self.assertEqual(again["focus"]["slept"], ["scan"])
        for row in (second, again):
            self.assertEqual((row["spent"], row["focus"]["read"]), (0, []))
            self.assertGreater(row["checks"], 0)
            self.assertTrue(row["optimal"])

    def test_new_question_needs_just_one_additional_field(self):
        client = Mock(last_total_tokens=1, return_value=dict(
            axis="planned", status="known", source="desk", quote="R17 计划 144 册", value="144"))
        last = switch_questions(Session(client, max_calls=1))["turns"][-1]
        client.assert_called_once()
        request = client.call_args.args[0]
        self.assertEqual((request["axis"], request["documents"]), ("planned", {"desk": DOCUMENTS["desk"]}))
        self.assertEqual(last["answers"], {"shortfall": 12})
        self.assertEqual(last["focus"]["read"], ["planned"])
        self.assertEqual(last["focus"]["awakened"], ["scan"])
        self.assertEqual(last["focus"]["dormant_by_goal"]["scanned"], ["scan"])

    def test_no_gain_can_later_support_a_different_goal_and_a_can_return_in_one_trial(self):
        app = domain({"a": slot("raw")},
                     [op("bad", ("hidden",), "x", check=lambda *_: False),
                      op("good", ("shown",), "x"), op("novel", ("other",), "y"),
                      op("wake", ("hidden",), "y")], {g: slot(g) for g in "xy"})
        for strategy in ("adaptive", "greedy"):
            with self.subTest(strategy=strategy):
                reads, bindings = Mock(side_effect=read), Mock(side_effect=bind)
                session = app.session(reader=reads, bind=bindings)
                first = session.ask(task("x"), strategy=strategy)
                self.assertEqual(first.history[1].decision, "no_gain")
                self.assertEqual(first.focus.dormant, ("hidden",))
                self.assertNotIn("hidden", first.app.axes)
                limits = Limits(read_budget=0)
                second = session.ask(task("y"), strategy=strategy, max_trials=1, limits=limits)
                self.assertEqual(second.focus.awakened, ("hidden",))
                self.assertEqual(second.history[1].added, ("hidden",))
                again = session.ask(task("x"), strategy=strategy, max_trials=1, limits=limits)
                self.assertEqual(again.focus.awakened, ("shown",))
                self.assertEqual(again.history[1].added, ("shown",))
                self.assertEqual((again.spent, second.spent), (0, 0))
                self.assertEqual((reads.call_count, bindings.call_count), (2, 2))
                self.assertEqual(set(app.axes), {"a"})
                if strategy == "adaptive":
                    self.assertFalse(again.comparison.optimal)

    def test_relation_can_sleep_even_while_the_axis_remains_active(self):
        app = engine(rule("x", "a", "b"), rule("y", "b", "c"))
        session = app.session(reader=read)
        first = session.ask(task("x"))
        next_turn = session.ask(task("y"))
        self.assertEqual(first.focus.active, ("a", "b"))
        self.assertEqual(next_turn.focus.active, ("b", "c"))
        self.assertEqual(next_turn.focus.slept, ("a",))
        self.assertEqual(next_turn.focus.dormant_by_goal, {"x": ("a", "b")})
        self.assertEqual(next_turn.focus.reused, ("b",))
        self.assertEqual(next_turn.focus.read, ("c",))
        both = session.ask(task("x", "y"), limits=Limits(read_budget=0))
        self.assertEqual(both.focus.awakened, ("a",))
        self.assertEqual(both.focus.by_goal, {"x": ("a", "b"), "y": ("b", "c")})
        self.assertFalse(both.focus.dormant_by_goal)
        self.assertEqual(first.focus.by_goal, {"x": ("a", "b")})

    def test_identity_uses_typed_slots_even_when_ask_labels_change(self):
        app = coverage({"A": "x", "B": "y"}, "xy")
        session = app.session(reader=read)
        left = session.ask(task("x"))
        right = session.ask(task("y"))
        self.assertEqual([h.history[1].hypothesis.requests[0].key for h in (left, right)], ["ask_1"]*2)
        self.assertNotEqual(left.focus.active, right.focus.active)
        again = session.ask(task("x"), strategy="joint", limits=Limits(read_budget=0))
        self.assertEqual((again.focus.awakened, again.spent), (left.focus.active, 0))
        self.assertEqual(again.comparison.observed, ())

    def test_new_cheaper_proof_can_replace_a_recalled_one(self):
        app = coverage({"dear": "x", "cheap": "x"}, "x")
        session = app.session(reader=read, bind=lambda q: Axis(
            q.field.role, q.question, 4 if q.field.role == "dear" else 1))
        first = session.ask(task("x"), max_trials=1, max_new_axes=1)
        self.assertEqual(first.focus.active, ("dear",))
        better = session.ask(task("x"), max_new_axes=1)
        self.assertEqual((better.focus.active, better.spent), (("cheap",), 1))
        self.assertEqual(better.comparison.point_for(0).cost, 1)
        self.assertEqual(better.focus.dormant_by_goal, {"x": ("dear",)})
        self.assertEqual(better.comparison.observed, ("cheap",))
        limited = session.ask(task("x"), max_trials=1, max_new_axes=1, limits=Limits(read_budget=0))
        self.assertEqual(limited.focus.active, ("cheap",))

    def test_even_an_unsolved_question_can_leave_a_usable_observation(self):
        app = domain({"a": slot("raw")}, [op("reject", ("u",), "x", check=lambda *_: False),
                                          op("reuse", ("u",), "y")], {g: slot(g) for g in "xy"})
        reader = Mock(side_effect=read)
        session = app.session(reader=reader, bind=bind)
        unresolved = session.ask(task("x"))
        self.assertEqual((unresolved.stop, unresolved.focus), ("no_gain", None))
        later = session.ask(task("y"), limits=Limits(read_budget=0))
        self.assertEqual(later.focus.awakened, ("u",))
        self.assertEqual(later.result.answers, {"y": 1})
        self.assertFalse(later.focus.dormant_by_goal)
        reader.assert_called_once()

    def test_recalled_operation_is_reverified_even_if_its_inputs_are_unchanged(self):
        valid = Mock(return_value=True)
        app = domain({"a": slot("raw")}, [],
                     reserve=[op("wrong", ("raw",), "answer", check=lambda *_: False),
                              op("right", ("raw",), "answer", check=valid)])
        session = app.session({"a": 1})
        first = session.ask(task("x"), max_new_axes=0)
        self.assertEqual(first.result.answers, {"x": 1})
        valid.return_value = False
        failed = session.ask(task("x"), max_trials=1, max_new_axes=0, limits=Limits(read_budget=0))
        self.assertEqual(failed.history[1].hypothesis.activate, ("right",))
        self.assertEqual(failed.history[1].decision, "no_gain")
        self.assertFalse(failed.result.answers)
        self.assertIsNone(failed.focus)


class SessionBoundaryTests(TestCase):
    def test_rechecking_never_uses_a_previous_answer_as_a_witness(self):
        app = engine(rule("x", "a", key="left"), rule("x", "b", key="right"))
        reader = Mock(return_value=supplied(2, "common"))
        session = app.session(reader=reader)
        first = session.ask(task("x"))
        self.assertEqual(first.result.answers, {"x": 2})
        again = session.ask(replace(task("x"), confirm=("x",)), limits=Limits(read_budget=0))
        self.assertEqual((again.stop, again.result.answers), ("needs_confirmation", {}))
        self.assertIsNone(again.focus)
        self.assertEqual(reader.call_count, 2)
        self.assertGreater(again.checks, 0)
        blocked = session.ask(task("x"), limits=Limits(checks=0))
        self.assertEqual((blocked.stop, blocked.focus), ("check_limit", None))

    def test_unknown_is_still_a_gap_and_is_not_charged_twice(self):
        app = coverage({"A": "x", "B": "y"}, "xy")
        reader = Mock(side_effect=lambda t, a: Observation("unknown") if a.key == "A" else read(t, a))
        session = app.session(reader=reader, bind=bind)
        self.assertIsNone(session.ask(task("x")).focus)
        second = session.ask(task("y"))
        self.assertEqual((second.focus.unknown, second.focus.dormant), (("A",), ()))
        again = session.ask(task("x"), limits=Limits(read_budget=0))
        self.assertEqual(again.follow_up.questions[0].status, "unknown")
        self.assertEqual((again.spent, reader.call_count), (0, 2))

    def test_mismatched_tasks_never_touch_source_and_exports_exclude_private_readings(self):
        app = engine(rule("x", "a"))
        reader = Mock(return_value=Observation("known", 872139, "private-source", "private-quote"))
        session = app.session(reader=reader)
        first = session.ask(task("x"))
        for t in (replace(task("x"), subject="other"), replace(task("x"), revision="2")):
            with self.assertRaises(ValueError):
                session.ask(t)
        reader.assert_called_once()
        again = session.ask(task("x"))
        self.assertEqual((first.spent, again.spent), (1, 0))
        data = json.dumps(again.to_dict())
        self.assertIn("focus", again.to_dict())
        self.assertNotIn("private-", data)
        self.assertNotIn("872139", data)
        self.assertEqual(app.session(reader=reader).ask(task("x")).spent, 1)
        self.assertIsNone(app.evolve(task("x"), reader=reader).focus)

    def test_conflict_in_an_alternative_retracts_and_clears_cached_evidence(self):
        app = coverage({"left": "x", "right": "x"}, "x")
        session = app.session(bind=bind, reader=lambda _, a: supplied(1 if a.key == "left" else 2, a.key))
        session.ask(task("x"), max_trials=1, max_new_axes=1)
        failed = session.ask(task("x"), max_new_axes=1)
        self.assertEqual((failed.stop, failed.result, failed.focus), ("conflict", None, None))
        self.assertEqual(failed.spent, 1)
        retry = session.ask(task("x"), max_trials=1, max_new_axes=1)
        self.assertEqual((retry.spent, retry.focus.reused), (1, ()))

    def test_reader_cannot_start_a_second_turn_inside_the_first(self):
        def reader(t, a):
            with self.assertRaises(RuntimeError):
                session.ask(replace(t, subject="other"))
            return read(t, a)

        session = engine(rule("x", "a")).session(reader=reader)
        self.assertEqual(session.ask(task("x")).result.answers, {"x": 1})
        self.assertEqual(session.ask(task("x")).spent, 0)
