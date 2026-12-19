"""Bounded extension trials. Only symbolic fixtures and in-process readers."""

from dataclasses import replace
import json
from unittest import TestCase

from .framework import Axis, Limits, Observation, Task
from .test_framework import task
from .test_inquiry import op, slot, supplied
from .test_reflection import domain


def bind(request):
    return Axis(request.field.role, request.question)


def read(_, axis):
    return supplied(1, axis.key)


class EvolutionTests(TestCase):
    def test_solved_tasks_do_not_open_optional_branches(self):
        app = domain({"a": slot("raw")}, [op("one", ("raw",), "answer"),
                                          op("two", ("other",), "answer")])
        run = app.evolve(task("x"), {"a": 1}, reader=self.fail, bind=self.fail)
        self.assertIs(run.app, app)
        self.assertEqual((run.stop, run.result.answers, len(run.history)), ("resolved", {"x": 1}, 1))

    def test_existing_observations_can_enable_an_operation_without_new_axes(self):
        method = op("make", ("raw",), "answer")
        app = domain({"a": slot("raw")}, [], reserve=[method])
        t = task("x")
        run = app.evolve(t, {"a": 4}, max_new_axes=0)
        self.assertEqual((run.stop, run.spent, run.checks), ("resolved", 1, 1))
        self.assertEqual(run.history[1].hypothesis.activate, ("make",))
        self.assertEqual(run.history[1].added, ())
        self.assertEqual(run.app.reopen(t, run.result.memory)["x"], 4)
        self.assertEqual(app.run(t, {"a": 4}).status, "no_candidate")
        with self.assertRaises(ValueError):
            app.reopen(t, run.result.memory)

    def test_shared_extension_beats_two_separate_additions(self):
        app = domain({"a": slot("raw")},
                     [op("left", ("left",), "x"), op("right", ("right",), "y"),
                      op("common_x", ("shared",), "x"), op("common_y", ("shared",), "y")],
                     {"x": slot("x"), "y": slot("y")})
        t = Task("subject", ("x", "y"), weights={"y": 5})
        run = app.evolve(t, reader=read, bind=bind, max_trials=1, max_new_axes=1)
        self.assertEqual((run.stop, run.spent), ("resolved", 1))
        self.assertEqual(run.history[1].added, ("shared",))
        self.assertEqual((run.history[1].gained, run.history[1].score), (("x", "y"), 6))
        self.assertEqual(set(run.app.axes), {"a", "shared"})

    def test_a_failed_branch_never_becomes_part_of_the_next_version(self):
        app = domain({"a": slot("raw")},
                     [op("join", ("raw", "first"), "x"), op("alt", ("raw", "second"), "x"),
                      op("third", ("third",), "y")],
                     {"x": slot("x"), "y": slot("y")})
        seen = []

        def reader(_, axis):
            seen.append(axis.key)
            return Observation("unknown") if axis.key == "first" else supplied(1, axis.key)

        run = app.evolve(task("x", "y"), reader=reader, bind=bind, max_trials=3)
        self.assertEqual((run.stop, run.result.answers), ("resolved", {"x": 2, "y": 1}))
        self.assertEqual(seen, ["a", "first", "third", "second"])
        self.assertEqual([h.decision for h in run.history],
                         ["baseline", "no_gain", "accepted", "accepted"])
        self.assertNotIn("first", run.app.axes)
        self.assertEqual(run.history[-1].parent, run.history[-2].version)
        self.assertEqual(run.history[2].parent, app.version)
        self.assertEqual(run.spent, 4)

    def test_trial_contributing_only_an_unrelated_subset_is_discarded(self):
        app = domain({"a": slot("raw")},
                     [op("bad", ("one", "two"), "x", check=lambda *_: False),
                      op("good", ("one",), "y")], {"x": slot("x"), "y": slot("y")})
        t = Task("s", ("x", "y"), protected=("x",))
        run = app.evolve(t, reader=read, bind=bind, max_trials=2)
        self.assertEqual([h.decision for h in run.history], ["baseline", "unused", "accepted"])
        self.assertEqual((run.result.answers, run.spent), ({"y": 1}, 2))
        self.assertNotIn("two", run.app.axes)

    def test_no_operator_no_unconstrained_growth(self):
        app = domain({"a": slot("raw")}, [])
        run = app.evolve(task("x"), reader=self.fail, bind=self.fail)
        self.assertEqual((run.stop, len(run.history), run.spent), ("no_candidate", 1, 0))


class EvidenceTests(TestCase):
    def setUp(self):
        self.app = domain({"a": slot("raw")}, [op("left", ("raw",), "answer"),
                                               op("right", ("other",), "answer")])
        self.t = Task("subject", ("x",), confirm=("x",))

    def test_reuse_preserves_source_ids_and_does_not_duplicate_charges(self):
        seen = []

        def reader(_, axis):
            seen.append(axis.key)
            return Observation("known", 2, "private-source-"+axis.key, "private-quote")

        run = self.app.evolve(self.t, reader=reader, bind=bind, limits=Limits(read_budget=2))
        self.assertEqual((seen, run.stop, run.spent), (["a", "other"], "resolved", 2))
        self.assertEqual(run.result.audit[0].status, "disjoint_sources")
        self.assertEqual(run.result.cycles[0].reused, ("a",))
        self.assertEqual(run.result.cycles[0].observed["a"].source, "private-source-a")
        self.assertEqual(run.result.spent, 1)
        self.assertNotIn("private-", json.dumps(run.to_dict()))

    def test_same_source_does_not_count_as_an_improvement(self):
        run = self.app.evolve(self.t, reader=lambda *_: supplied(1, "same"))
        self.assertEqual((run.stop, run.result.answers), ("no_gain", {}))
        self.assertEqual(run.history[1].status, "needs_confirmation")
        self.assertIs(run.app, self.app)

    def test_disagreement_or_out_of_scope_retracts_every_answer(self):
        for observation, status in [(supplied(2, "other"), "conflict"),
                                    (Observation("outside", source="other"), "outside")]:
            run = self.app.evolve(self.t, {"a": 1}, reader=lambda *_: observation)
            self.assertEqual(run.stop, status)
            self.assertIsNone(run.result)
            self.assertIs(run.app, self.app)
            self.assertTrue(run.history[-1].conflict)

    def test_extension_cannot_hide_a_conflict_with_an_already_solved_goal(self):
        app = domain({"a": slot("raw")},
                     [op("start", ("raw",), "x"), op("challenge", ("new",), "x"),
                      op("more", ("new",), "y")], {"x": slot("x"), "y": slot("y")})
        run = app.evolve(task("x", "y"), {"a": 3}, reader=read)
        self.assertEqual(run.history[0].gained, ("x",))
        self.assertEqual((run.stop, run.history[-1].conflict, run.result), ("conflict", ("x",), None))

    def test_late_conflict_retracts_an_earlier_accepted_version(self):
        app = domain({"a": slot("unused")},
                     [op("first", ("one",), "x"), op("conflicting", ("one", "two"), "x"),
                      op("second", ("two",), "y")], {"x": slot("x"), "y": slot("y")})
        t = Task("s", ("x", "y"), weights={"x": 3})
        run = app.evolve(t, bind=bind, reader=lambda _, a: supplied(1 if a.key == "one" else 2, a.key))
        self.assertEqual([h.decision for h in run.history], ["baseline", "accepted", "conflict"])
        self.assertIs(run.app, app)
        self.assertIsNone(run.result)
        self.assertEqual(run.spent, 2)

    def test_rejected_operation_and_replacement_share_only_the_reading(self):
        app = domain({"a": slot("raw")}, [],
                     reserve=[op("fail", ("other",), "answer", check=lambda *_: False),
                              op("pass", ("other",), "answer")])
        calls = []

        def reader(_, axis):
            calls.append(axis.key)
            return supplied(3, "one")

        run = app.evolve(task("x"), reader=reader, limits=Limits(read_budget=1, checks=2))
        self.assertEqual((run.stop, run.spent, run.checks), ("resolved", 1, 2))
        self.assertEqual(calls, ["ask_1"])
        self.assertEqual(run.history[-1].reused, ("ask_1",))
        self.assertEqual(tuple(o.key for o in run.app.domain.operators), ("pass",))
        self.assertEqual(tuple(o.key for o in run.app.domain.reserve), ("fail",))
        limited = app.evolve(task("x"), reader=reader, limits=Limits(checks=1))
        self.assertEqual((limited.stop, limited.checks), ("check_limit", 1))
        self.assertIs(limited.app, app)

    def test_repeated_slots_remain_distinct(self):
        app = domain({"a": slot("raw")}, [op("pair", ("new", "new"), "answer")])
        run = app.evolve(task("x"), reader=read,
                         bind=lambda q: Axis(f"input_{q.ordinal}", q.question))
        self.assertEqual((run.result.answers, run.spent), ({"x": 2}, 2))
        self.assertEqual(run.history[1].added, ("input_1", "input_2"))
        with self.assertRaises(ValueError):
            app.evolve(task("x"), reader=self.fail, bind=bind)

    def test_temporary_label_can_change_meaning_after_a_successful_trial(self):
        app = domain({"a": slot("raw")},
                     [op("start", ("raw",), "x"), op("first", ("lost",), "x"),
                      op("second", ("alternate",), "x"), op("third", ("last",), "y")],
                     {"x": slot("x"), "y": slot("y")})
        t = Task("s", ("x", "y"), confirm=("x",), weights={"x": 3})
        seen = {}

        def reader(_, axis):
            self.assertNotIn(axis.key, seen)
            seen[axis.key] = axis.question
            return Observation("unknown") if "lost" in axis.question else supplied(1, axis.key)

        run = app.evolve(t, reader=reader, max_trials=3)
        self.assertEqual(run.stop, "resolved")
        self.assertIn("lost", seen["ask_1"])
        self.assertNotIn("ask_1", run.app.axes)
        self.assertEqual(run.history[-1].hypothesis.requests[0].key, "ask_1")
        self.assertIn("last", seen[run.history[-1].added[0]])
        self.assertEqual(run.result.answers, {"x": 1, "y": 1})

    def test_shared_candidate_remains_useful_after_one_premise_is_missing(self):
        app = domain({"a": slot("raw")},
                     [op("first", ("raw", "other"), "x"),
                      op("second", ("raw", "shared"), "x"),
                      op("third", ("shared",), "y"), op("fourth", ("other",), "z")],
                     {"x": slot("x"), "y": slot("y"), "z": slot("z")})
        t = Task("s", ("x", "y", "z"), weights={"z": 3})

        def reader(_, axis):
            if axis.key in ("a", "other"):
                return Observation("unknown")
            return supplied(1, axis.key)

        run = app.evolve(t, reader=reader, bind=bind)
        self.assertEqual(run.result.answers, {"y": 1})
        self.assertNotIn("other", run.app.axes)


class LimitTests(TestCase):
    def setUp(self):
        self.app = domain({"a": slot("raw")},
                          [op("one", ("first",), "x"), op("two", ("second",), "y")],
                          {"x": slot("x"), "y": slot("y")})
        self.t = Task("s", ("x", "y"), weights={"y": 3})

    def test_trial_limit_and_total_added_axes_prioritize_requested_goals(self):
        run = self.app.evolve(self.t, reader=read, max_trials=1)
        self.assertEqual((run.stop, run.result.answers), ("trial_limit", {"y": 1}))
        t = replace(self.t, protected=("x",))
        run = self.app.evolve(t, reader=read, max_new_axes=1)
        self.assertEqual((run.stop, run.result.answers, run.spent), ("axis_limit", {"x": 1}, 1))
        self.assertEqual(self.app.evolve(t, reader=self.fail, max_trials=0).stop, "trial_limit")
        self.assertEqual(self.app.evolve(t, reader=self.fail, max_new_axes=0).stop, "axis_limit")

    def test_later_trial_cannot_reset_the_read_budget(self):
        run = self.app.evolve(self.t, reader=read, limits=Limits(read_budget=1))
        self.assertEqual((run.stop, run.spent, run.result.answers), ("read_limit", 1, {"y": 1}))
        self.assertEqual(len(run.app.axes), 2)
        self.assertEqual(run.history[-1].decision, "incomplete")

    def test_protected_memory_survives_an_unusable_expansion(self):
        t = replace(self.t, protected=("x", "y"))
        run = self.app.evolve(t, reader=read, limits=Limits(capacity=1))
        self.assertEqual((run.stop, run.result.answers), ("capacity", {"y": 1}))
        self.assertEqual(run.app.reopen(t, run.result.memory)["y"], 1)

    def test_invalid_controls_are_rejected_before_any_read(self):
        for kwargs in ({"max_trials": False}, {"max_trials": -1}, {"max_new_axes": -1}):
            with self.assertRaises(ValueError):
                self.app.evolve(self.t, reader=self.fail, **kwargs)
