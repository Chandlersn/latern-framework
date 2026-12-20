"""Mechanism controls for feedback-triggered projection and blind evaluation."""

from dataclasses import replace
import json
import re
from unittest import TestCase
from unittest.mock import Mock

from . import Contrast, Field, Limits, Record, Schema, Task
from .discovery import propose
from .feedback_study import TABLES, blind, domain, fold, load, paired_trial
from .framework import Observation
from .test_framework import engine, task
from .test_inquiry import supplied
from .test_premise_routes import read, step
from .test_preservation import CHECK, guarded


def table(keys="abc", goal="x"):
    return Schema(goal, "documented example", {k: Field("unit", "observed_number", "sample")
                                                for k in keys}, {"observed": "direct readings"})


def fork():
    # Four groups. b only separates the first two, c only the last two.
    return tuple(Record(str(i), dict(a=i//16, b=(i//8) % 2, c=(i//4) % 2),
                        str(i//16 * 2 + ((i//8) % 2 if i < 16 else (i//4) % 2)))
                 for i in range(32))


def start(schema, reader=None, facts=None):
    session = domain(schema).session(facts, reader=reader)
    outcome = session.ask(task(schema.goal))
    return session, outcome


class FeedbackTests(TestCase):
    def setUp(self):
        self.schema = table()
        self.rows = fork()
        self.reference = Contrast(self.schema, self.rows)

    def test_feedback_changes_the_second_question_without_seeing_other_values(self):
        for value, expected in ((0, ("a", "b")), (1, ("a", "c"))):
            calls = []

            def reader(t, a):
                self.assertEqual(a.key, expected[len(calls)])
                calls.append(a.key)
                return Observation("known", value, "source_private", "quote_private")

            s, original = start(self.schema, reader)
            self.assertFalse(calls)
            p = s.investigate(self.reference)
            self.assertEqual(p.trigger.reason, "unsupported")
            self.assertEqual((p.spent, tuple(calls)), (2, expected))
            self.assertEqual(p.status, "reference_agreement")
            self.assertEqual(sum(p.votes.values()), 8)
            self.assertEqual(p.steps[0].predictions["是"], {"0": 8, "1": 8})
            self.assertEqual(p.steps[0].predictions["否"], {"2": 8, "3": 8})
            self.assertTrue(all(step.gain > 0 for step in p.steps))
            self.assertNotIn("private", json.dumps(p.to_dict()))
            self.assertEqual(original.stop, "no_candidate")
            self.assertFalse(original.result.answers or original.reduction)
            self.assertEqual(s.distill().status, "empty")

    def test_no_reader_proposes_a_specific_question_without_spending(self):
        s, _ = start(self.schema)
        p = s.investigate(self.reference)
        self.assertEqual(p.status, "needs_evidence")
        question, = p.steps
        self.assertEqual((question.requested, question.estimated_cost), (("a",), 1))
        self.assertEqual((p.spent, question.read, question.response), (0, (), None))
        self.assertEqual(question.basis.evidence, self.schema.evidence)

    def test_equal_conditional_distributions_are_not_a_contrast(self):
        schema = table("a")
        rows = tuple(Record(str(i), {"a": i % 2}, str((i//2) % 2)) for i in range(16))
        candidate, = propose(rows, (), schema)
        self.assertEqual((candidate.errors_removed, candidate.pairs_split), (0, 32))
        s, _ = start(schema, self.fail)
        report = s.investigate(Contrast(schema, rows))
        self.assertEqual((report.status, report.spent, report.steps), ("no_contrast", 0, ()))
        self.assertEqual(report.votes, {"0": 8, "1": 8})

    def test_unknown_is_charged_once_never_a_negative_response(self):
        def reader(t, a):
            return Observation("unknown") if a.key == "a" else supplied(0, a.key)

        s, _ = start(self.schema, reader)
        p = s.investigate(self.reference, limits=Limits(read_budget=2))
        self.assertIsNone(p.steps[0].response)
        self.assertEqual(p.steps[1].requested, ("b",))
        self.assertEqual((p.status, p.spent, sum(p.votes.values())), ("read_limit", 2, 16))
        again = s.investigate(self.reference, limits=Limits(read_budget=0))
        self.assertFalse(again.spent)
        self.assertEqual(again.steps[0].reused, ("b",))
        self.assertEqual(again.votes, p.votes)

    def test_budgets_never_force_an_unchecked_new_question(self):
        for policy, reason in ((Limits(search_limit=1), "search_limit"),
                               (Limits(read_budget=0), "read_limit")):
            s, _ = start(self.schema, self.fail)
            p = s.investigate(self.reference, limits=policy)
            self.assertEqual((p.status, p.spent), (reason, 0))
        s, _ = start(self.schema, read)
        p = s.investigate(self.reference, limits=Limits(rounds=1))
        self.assertEqual((p.status, len(p.steps)), ("round_limit", 1))

    def test_unregistered_roles_and_duplicate_ids_cannot_seed_a_vote(self):
        ids = replace(self.schema, fields={k: Field("unit", "id", "sample") for k in "abc"})
        s, _ = start(ids, self.fail)
        self.assertEqual(s.investigate(Contrast(ids, self.rows)).status, "no_contrast")
        with self.assertRaises(ValueError):
            Contrast(table("x"), self.rows)
        with self.assertRaises(ValueError):
            Contrast(self.schema, self.rows + self.rows[:1])
        with self.assertRaises(ValueError):
            Contrast(self.schema, [Record("u", {"a": 0}, "1")])
        with self.assertRaises(ValueError):
            s.investigate(self.reference)

    def test_unseen_object_and_revision_boundaries_are_enforced(self):
        s = domain(self.schema).session(reader=self.fail)
        with self.assertRaises(ValueError):
            s.investigate(self.reference)
        s.ask(Task(self.rows[0].uid, ("x",)))
        with self.assertRaises(ValueError):
            s.investigate(self.reference)
        with self.assertRaises(ValueError):
            s.ask(Task(self.rows[0].uid, ("x",), revision="new"))
        s, _ = start(self.schema, self.fail)
        with self.assertRaises(ValueError):
            s.investigate(Contrast(table(goal="other"), self.rows))

    def test_a_shared_principle_is_found_without_declaring_a_requirement(self):
        app = engine(step("x", "a", key="first"), step("x", "b", key="second"))
        reader = Mock(side_effect=read)
        s = app.session(reader=reader)
        original = s.ask(task("x"))
        self.assertEqual(original.stop, "resolved")
        self.assertEqual(s.inquiry_gaps[0].reason, "shared_principle")
        self.assertEqual(s.inquiry_gaps[0].dependencies, ("other",))
        before = original.to_dict()
        p = s.investigate(self.reference)
        self.assertEqual(p.steps[0].reused, ("a",))
        self.assertEqual(p.steps[1].read, ("c",))
        self.assertEqual((p.spent, reader.call_count), (1, 3))
        self.assertEqual(original.to_dict(), before)
        self.assertEqual(s.distill().replay(task("x")).answers, {"x": 1})

    def test_distinct_paths_do_not_start_an_unnecessary_inquiry(self):
        app = engine(step("x", "a", key="first"), step("x", "b", key="second", basis="diff"))
        reader = Mock(side_effect=read)
        s = app.session(reader=reader)
        s.ask(task("x"))
        self.assertFalse(s.inquiry_gaps)
        self.assertEqual(s.investigate(self.reference).status, "not_needed")
        self.assertEqual(reader.call_count, 2)

    def test_a_premise_gap_with_no_missing_registered_rule_can_trigger_a_projection(self):
        app = engine(step("x", "a", key="first", basis="pack"),
                     step("x", "b", key="second", basis="pack"))
        s = app.session(reader=read)
        t = guarded(Task("s", ("x",), confirm=("x",)), CHECK)
        out = s.ask(t, strategy="minimal")
        self.assertEqual((out.stop, out.follow_up), ("needs_premise_check", None))
        report = s.investigate(self.reference)
        self.assertEqual(report.trigger.reason, "premise_missing")
        self.assertEqual(report.steps[-1].requested, ("c",))
        self.assertIsNone(out.reduction.plan)
        self.assertEqual(s.ask(t, strategy="minimal").stop, "needs_premise_check")

    def test_provenance_uncertainty_cannot_be_repaired_by_a_vote(self):
        app = engine(step("x", "a", key="first", basis="pack"),
                     step("x", "b", key="second", basis="count"))
        reader = Mock(side_effect=read)
        s = app.session(reader=reader)
        s.ask(replace(task("x"), preserve=(CHECK,)))
        self.assertEqual(s.investigate(self.reference).status, "needs_registration")
        self.assertEqual(reader.call_count, 2)

    def test_dormant_evidence_is_reused_before_requesting_new_fields(self):
        app = engine(step("y", "a"), step("x", "b", key="first"), step("x", "c", key="second"))
        reader = Mock(side_effect=read)
        session = app.session(reader=reader)
        session.ask(task("y"))
        out = session.ask(task("x"))
        self.assertIn("a", out.focus.dormant)
        result = session.investigate(self.reference, limits=Limits(read_budget=0))
        self.assertEqual((result.spent, result.steps[0].reused), (0, ("a",)))
        self.assertEqual(reader.call_count, 3)

    def test_conflicting_reading_clears_the_session_without_reusing_an_old_claim(self):
        app = engine(step("x", "b"))

        def reader(t, a):
            return Observation("conflict", source="doc") if a.key == "a" else read(t, a)

        s = app.session(reader=reader)
        s.ask(task("x"))
        p = s.investigate(self.reference)
        self.assertEqual((p.status, p.majority), ("conflict", None))
        self.assertEqual(s.distill().status, "empty")
        self.assertFalse(s.inquiry_gaps)

    def test_no_matching_reference_does_not_erase_the_original_review(self):
        # A value can be a valid observation in its own right but unsuitable
        # for a numeric cut. This is not a conflict between source records.
        def reader(t, a):
            return supplied("text" if a.key == "a" else 1, a.key)

        s = engine(step("x", "b")).session(reader=reader)
        s.ask(task("x"))
        report = s.investigate(self.reference)
        self.assertEqual((report.status, report.majority), ("outside_reference", None))
        self.assertEqual(s.distill().replay(task("x")).answers, {"x": 1})

    def test_votes_are_never_used_to_fill_in_missing_origins_or_lost_answers(self):
        s, _ = start(self.schema, reader=read)
        vote = s.investigate(self.reference)
        self.assertIsNotNone(vote.majority)
        next_review = s.ask(task("x"), limits=Limits(read_budget=0))
        self.assertEqual((next_review.stop, next_review.result.answers), ("no_candidate", {}))
        self.assertEqual(s.distill(task("x")).status, "no_candidate")

    def test_projection_can_be_a_relationship_from_registered_theory(self):
        schema = Schema("x", "measurement protocol", {
            "width": Field("mm", "transverse", "item"),
            "height": Field("mm", "longitudinal", "item"),
        }, {"shape": "同一对象的长宽比"})
        rows = tuple(Record(str(i), dict(width=i, height=i*(1+i % 2)), str(i % 2)) for i in range(1, 9))
        ref = Contrast(schema, rows)
        s, _ = start(schema, self.fail)
        self.assertEqual(s.investigate(ref, limits=Limits(read_budget=1)).status, "read_limit")
        s, _ = start(schema, facts={"width": 3, "height": 6})
        p = s.investigate(ref)
        self.assertEqual((p.steps[0].projection.op, p.majority, p.spent), ("ratio", "1", 2))
        self.assertEqual(p.steps[0].basis.principle.key, "shape")


class CorpusTests(TestCase):
    def test_blind_inputs_exclude_identifiers_goals_and_entire_duplicate_profiles(self):
        for table, expected in zip(TABLES, ((178, 13), (214, 9), (101, 16))):
            schema, records = load(table)
            self.assertEqual((len(records), len(schema.fields)), expected)
            self.assertNotIn(table.goal, schema.fields)
            self.assertTrue({"-", "*", "id", "animal_name"}.isdisjoint(schema.fields))
            folds = [set() for _ in range(5)]
            for r in records:
                folds[fold(r.fields)].add(tuple(r.fields.values()))
            self.assertTrue(all(folds))
            self.assertEqual(sum(map(len, folds)), len(set().union(*folds)))

    def test_unread_fields_cannot_leak_into_selected_questions(self):
        schema = table()
        app = domain(schema)
        ref = Contrast(schema, fork())
        first = blind(app, ref, "new", {"a": 0, "b": 1}, 2, True)
        second = blind(app, ref, "new", {"a": 0, "b": 1, "c": 0}, 2, True)
        self.assertEqual(first, second)
        fixed = blind(app, ref, "new", {"a": 1, "b": 1}, 2, False)
        dynamic = blind(app, ref, "new", {"a": 1, "c": 1}, 2, True)
        self.assertEqual(fixed.steps[0], dynamic.steps[0])
        self.assertNotEqual(fixed.steps[1].projection, dynamic.steps[1].projection)

    def test_paired_model_interface_sees_one_field_and_no_reference_label(self):
        def extract(req):
            self.assertEqual(req["operation"], "observe")
            (source, text), = req["documents"].items()
            self.assertNotIn("cultivar", text)
            self.assertIn(req["axis"], text)
            value, = re.findall(r"记录值为 (.*?)。", text)
            return dict(axis=req["axis"], status="known", source=source, quote=text, value=value)

        client = Mock(side_effect=extract, last_total_tokens=1)
        simulated = paired_trial(client)
        self.assertEqual(simulated["trials"], paired_trial()["trials"])
        self.assertLessEqual(client.call_count, 6)
        self.assertEqual(simulated["requests"], client.call_count)
