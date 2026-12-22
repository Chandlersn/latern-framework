"""A unanimous subset can have a useful rival outside its last split."""

from collections import Counter
import json
import re
from unittest import TestCase
from unittest.mock import Mock

from lantern import Contrast, Field, Limits, Record, Schema
from lantern.studies.feedback_study import paired_trial
from lantern.framework import Observation
from lantern.studies.review_study import _either, _flags, regions
from lantern.tests.support import fork, start, table
from lantern.tests.support import task


ONE = Limits(read_budget=1)


def simple(groups=((0, 0, 6), (0, 1, 2), (1, 0, 1), (1, 1, 7))):
    values = [(a, b) for a, b, count in groups for _ in range(count)]
    return tuple(Record(f"private-{i}", dict(a=a, b=b), "AB"[a])
                 for i, (a, b) in enumerate(values))


def known(value):
    return Observation("known", value, "private-source", "private-quote")


def single(last, rows=None):
    schema = table("ab")
    reader = Mock(side_effect=[known(0), last])
    session, original = start(schema, reader)
    vote = session.investigate(Contrast(schema, rows or simple()))
    return session, reader, original, vote


class ChallengeTests(TestCase):
    def test_opposition_only_prompts_review_and_cannot_supply_a_proof(self):
        session, reader, result, vote = single(known(1))
        snapshot = vote.to_dict()
        self.assertEqual((vote.status, vote.votes), ("reference_agreement", {"A": 8}))
        zero = session.challenge()
        self.assertEqual((zero.status, zero.pivot, zero.warning), ("read_limit", "a", None))
        self.assertEqual(reader.call_count, 1)
        check = session.challenge(limits=ONE)
        self.assertEqual((check.spent, check.status, check.warning), (1, "opposed", True))
        self.assertEqual(check.votes, {"A": 2, "B": 7})
        self.assertEqual(check.step.requested, ("b",))
        self.assertEqual(check.step.basis.evidence, "documented example")
        self.assertNotIn("private", json.dumps(check.to_dict()))
        self.assertEqual(vote.to_dict(), snapshot)
        self.assertFalse(result.result.answers)
        self.assertEqual(session.distill().status, "empty")
        again = session.challenge()
        self.assertEqual((again.votes, again.spent, again.step.reused), (check.votes, 0, ("b",)))
        self.assertEqual(reader.call_count, 2)
        self.assertFalse(session.ask(task("x")).result.answers)
        self.assertEqual(session.challenge().status, "not_applicable")

    def test_ties_and_missing_reads_are_different(self):
        rows = simple(((0, 0, 6), (0, 1, 2), (1, 0, 2), (1, 1, 2)))
        for response, status, flag in ((known(1), "tie", True), (known(0), "favours_original", False),
                                       (Observation("unknown"), "unknown", None),
                                       (known("text"), "outside_reference", None)):
            session, reader, _, _ = single(response, rows)
            check = session.challenge(limits=ONE)
            self.assertEqual((check.status, check.warning, check.spent), (status, flag, 1))
            if flag is None:
                self.assertFalse(check.votes)
            if status == "unknown":
                self.assertEqual(session.challenge(limits=ONE).status, "unknown")
                self.assertEqual(reader.call_count, 2)

    def test_unavailable_read_previews_the_selected_question(self):
        schema = table("ab")
        session, _ = start(schema, facts={"a": 0})
        session.investigate(Contrast(schema, simple()))
        check = session.challenge(limits=ONE)
        self.assertEqual((check.status, check.step.requested), ("needs_evidence", ("b",)))
        self.assertEqual((check.spent, check.warning, check.step.response), (0, None, None))

    def test_a_source_conflict_invalidates_the_pending_check(self):
        for status in ("outside", "conflict"):
            session, _, _, _ = single(Observation(status, source="source"))
            self.assertEqual(session.challenge(limits=ONE).status, status)
            self.assertFalse(session.inquiry_gaps)
            self.assertEqual(session.challenge(limits=ONE).status, "not_applicable")

    def test_only_latest_investigation_can_be_checked(self):
        session, reader, _, _ = single(known(1))
        ref = Contrast(table("ab"), simple())
        session.investigate(ref, limits=Limits(search_limit=1))
        self.assertEqual(session.challenge(limits=ONE).status, "not_applicable")
        self.assertEqual(reader.call_count, 1)
        with self.assertRaises(ValueError):
            session.challenge(scope="chosen_by_test")
        with self.assertRaises(AttributeError):
            ref.records = ()

    def test_both_scan_and_fit_bounds_precede_new_reads(self):
        session, reader, _, _ = single(known(1))
        for budget, reached in ((1, False), (16, True)):
            check = session.challenge(limits=Limits(search_limit=budget))
            self.assertEqual((check.status, bool(check.exclusions)), ("search_limit", reached))
            self.assertIsNone(check.warning)
        self.assertEqual(reader.call_count, 1)

    def test_all_same_without_a_question_has_no_rivals(self):
        s, reader, _, vote = single(known(0), simple()[:8])
        self.assertFalse(vote.steps)
        check = s.challenge(limits=ONE)
        self.assertEqual((check.status, check.warning), ("no_rivals", None))
        reader.assert_not_called()

    def test_the_first_exclusion_is_distinct_from_withholding_a_field(self):
        schema, rows = table(), fork()
        s, _ = start(schema, facts=dict(a=0, b=0))
        p = s.investigate(Contrast(schema, rows))
        review = s.challenge()
        first, last = review.exclusions
        self.assertEqual(first.disappeared, ("2", "3"))
        self.assertEqual(first.removed, {"2": 8, "3": 8})
        self.assertEqual(last.disappeared, ("1",))
        self.assertEqual(last.kept, p.votes)
        self.assertEqual(review.without["a"].votes, {"0": 8, "2": 4, "3": 4})
        self.assertEqual(review.without["b"].votes, {"0": 8, "1": 8})
        self.assertEqual(review.pivot, "a")
        with self.assertRaises(TypeError):
            review.without["a"].votes["1"] = 10

    def test_withdrawing_a_shared_input_releases_every_dependent_condition(self):
        schema = Schema("x", "measurements", {
            "h": Field("mm", "longitudinal", "sample"),
            "u": Field("mm", "transverse", "sample"),
            "v": Field("mm", "transverse", "sample"),
        }, {"shape": "length ratios"})
        rows = tuple(Record(str(i), dict(h=4, u=2+i//8, v=2+i//4 % 2), str(i//4))
                     for i in range(16))
        s, _ = start(schema, self.fail, facts=dict(rows[0].fields))
        p = s.investigate(Contrast(schema, rows))
        check = s.challenge(limits=ONE)
        self.assertEqual((len(p.steps), p.spent, check.pivot), (2, 3, "h"))
        self.assertEqual(check.without["h"].questions, (1, 2))
        self.assertEqual(check.without["h"].votes, Counter(r.label for r in rows))
        self.assertEqual((check.status, check.warning), ("no_contrast", None))
        for key, item in check.without.items():
            # Independent replay of just the surviving predicates.
            expected = Counter(r.label for r in rows if all(
                key in t.projection.inputs or t.projection.read(r.fields) == t.response for t in p.steps))
            self.assertEqual(item.votes, expected)

    def test_separating_only_two_other_classes_is_not_a_challenge(self):
        rows = tuple(Record(str(i), dict(a=i//8, b=i % 2), "A" if i < 8 else "BC"[i % 2])
                     for i in range(16))
        session, reader, _, _ = single(known(1), rows)
        self.assertEqual(session.challenge(limits=ONE).status, "no_contrast")
        self.assertEqual(reader.call_count, 1)

    def test_a_numeric_range_is_closed_and_needs_no_more_observations(self):
        schema = table("a")
        rows = tuple(Record(str(i), {"a": v}, "A" if v < 8 else "B")
                     for i, v in enumerate([0]*4 + [2]*4 + [8]*4))
        ref = Contrast(schema, rows)
        for value, position in ((0, "within"), (1, "within"), (2, "within"),
                                (-1, "below"), (3.14159, "above")):
            reader = Mock(return_value=known(value))
            s, _ = start(schema, reader)
            vote = s.investigate(ref)
            self.assertEqual(vote.votes, {"A": 8})
            check = s.challenge()
            self.assertEqual(check.exclusions[0].position, position)
            self.assertEqual(check.outside_span, position != "within")
            self.assertIsNone(check.warning)
            self.assertEqual((check.spent, reader.call_count), (0, 1))
            self.assertNotIn("3.14159", json.dumps(check.to_dict()))

    def test_measure_relationship_before_checking_the_span(self):
        schema = Schema("x", "measurements", {
            "h": Field("mm", "longitudinal", "sample"),
            "w": Field("mm", "transverse", "sample"),
        }, {"shape": "length ratios"})
        rows = tuple(Record(str(i), dict(h=1+i % 2, w=1), str(i % 2)) for i in range(8))
        for h, expected in ((10, False), (11, True)):
            s, _ = start(schema, self.fail, facts=dict(h=h, w=10))
            self.assertEqual(s.investigate(Contrast(schema, rows)).votes, {"0": 4})
            self.assertEqual(s.challenge().outside_span, expected)

    def test_categories_have_no_numeric_span(self):
        schema = Schema("x", "dictionary", {"a": Field("category", "observed_category", "sample")},
                        {"observed": "documented observations"})
        rows = tuple(Record(str(i), {"a": str(i % 2)}, str(i % 2)) for i in range(8))
        s, _ = start(schema, facts={"a": "0"})
        self.assertEqual(s.investigate(Contrast(schema, rows)).status, "reference_agreement")
        check = s.challenge()
        self.assertIsNone(check.exclusions[0].position)
        self.assertIsNone(check.outside_span)

    def test_failed_question_does_not_exclude_any_rows_or_renumber_answers(self):
        schema = table("uab")
        rows = tuple(Record(r.uid, {"u": r.fields["a"], **r.fields}, r.label) for r in simple())
        reader = Mock(side_effect=[Observation("unknown"), known(0), known(1)])
        s, _ = start(schema, reader)
        vote = s.investigate(Contrast(schema, rows))
        self.assertIsNone(vote.steps[0].response)
        check = s.challenge(limits=ONE)
        self.assertEqual([e.number for e in check.exclusions], [2])
        self.assertEqual(tuple(check.without), ("a",))
        self.assertEqual(check.step.requested, ("b",))


class ReviewStudyTests(TestCase):
    def test_reference_overlap_is_removed_before_scoring(self):
        schema, train, held, removed = regions()
        self.assertEqual((len(schema.fields), len(train), len(held), removed), (19, 210, 1888, 212))
        self.assertNotIn(schema.goal, schema.fields)
        self.assertTrue({r.uid for r in train}.isdisjoint(r.uid for r in held))
        self.assertTrue({tuple(r.fields.values()) for r in train}.isdisjoint(
            tuple(r.fields.values()) for r in held))

    def test_no_answer_is_never_counted_as_passed_or_detected(self):
        result = _flags(dict(a=True, b=False, c=None, d=True), {"a", "b", "c"})
        self.assertEqual(result, dict(assessed=3, flagged_errors=1, flagged_correct=1,
                                      missed_errors=2, kept=1, kept_errors=1, unassessed_errors=1))
        for v in (True, False, None):
            self.assertTrue(_either(v, True))
            self.assertIs(_either(False, v), v)
        self.assertIsNone(_either(None, False))

    def test_model_only_extracts_individual_readings(self):
        def extract(req):
            (source, text), = req["documents"].items()
            self.assertNotIn("cultivar", text)
            value, = re.findall(r"记录值为 (.*?)。", text)
            return dict(axis=req["axis"], status="known", source=source, quote=text, value=value)

        client = Mock(side_effect=extract, last_total_tokens=1)
        result = paired_trial(client, challenge=True)
        self.assertEqual(result["trials"], paired_trial(challenge=True)["trials"])
        self.assertEqual(client.call_count, sum(r["spent"] + r["review"]["spent"]
                                                for r in result["trials"].values()))
        self.assertLessEqual(client.call_count, 8)
