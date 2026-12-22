"""Distinguish an interaction from another threshold, another input or a new source."""

from collections import Counter
from fractions import Fraction
from itertools import product
import json
import re
from unittest import TestCase
from unittest.mock import Mock

from lantern import Contrast, Projection, Record, ReviewPolicy, Task
from lantern.studies.budget_study import REVIEW, example, split
from lantern.studies.feedback_study import domain
from lantern.framework import Observation
from lantern.framework.evaluation.interaction import _additive, _difference, _fit, _loss, partition
from lantern.studies.interaction_study import _paired, crossed, paired_trial, replay, score


class RereadingTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app, cls.ref, _ = example()
        cls.policy = ReviewPolicy.fit(cls.app, cls.ref, crossed(), scope="auto", reproject=True)

    def sample(self, a=.155, b=.155, subject="new"):
        def observe(task, axis):
            value = {"a": a, "b": b}[axis.key]
            if isinstance(value, Observation):
                return value
            return Observation("known", value, "private-source", "private-quote")

        reader = Mock(side_effect=observe)
        s = self.app.session(reader=reader)
        outcome = s.ask(Task(subject, ("group",)))
        vote = s.investigate(self.ref)
        return s, reader, outcome, vote

    def test_unseen_inputs_with_same_answers_but_different_interaction(self):
        for value, expected in ((.155, 0), (.415, 1)):
            self.assertNotIn((.155, value), {tuple(row.fields.values()) for row in crossed()})
            s, reader, outcome, vote = self.sample(b=value)
            before = self.policy.reproject(s)
            self.assertEqual(before.phase, "before")
            self.assertEqual((before.risk, before.status), (.5, "no_pair"))
            self.assertEqual(reader.call_count, 1)
            check = s.challenge(limits=REVIEW, scope="auto")
            self.assertEqual(check.warning, False)
            self.assertEqual([t.response for t in (*vote.steps, check.step)], ["是", "是"])
            self.assertEqual(vote.votes, {"A": 8})
            reader.side_effect = self.fail
            after = self.policy.reproject(s)
            self.assertEqual((after.phase, after.status, after.selected), ("after", "validated", "joint"))
            self.assertEqual((after.risk, after.spent, reader.call_count), (expected, 0, 2))
            self.assertEqual(after.scores["single"], .5)
            self.assertEqual(after.scores["matched"], .5)
            self.assertEqual(after.tables["matched"].cuts, after.tables["joint"].cuts)
            self.assertEqual(after.tables["joint"].probabilities, (0, 1, 1, 0))
            self.assertEqual(after.tables["joint"].fit_counts, (16, 16, 16, 16))
            self.assertEqual(after, self.policy.reproject(s))
            dump = json.dumps(after.to_dict())
            for private in ("private", ".155", ".415", "cal0"):
                self.assertNotIn(private, dump)
            self.assertFalse(outcome.result.answers)
            self.assertEqual(s.distill().status, "empty")
            self.assertFalse(s.ask(Task("new", ("group",))).result.answers)
            self.assertEqual(self.policy.reproject(s).status, "not_applicable")

    def test_before_projection_cannot_peek_into_known_but_unasked_facts(self):
        reports = []
        for v in (.11, .44):
            s = self.app.session(dict(a=.155, b=v))
            s.ask(Task("new", ("group",)))
            s.investigate(self.ref)
            reports.append(self.policy.reproject(s))
        self.assertEqual(reports[0], reports[1])
        self.assertEqual(reports[0].spent, 0)

    def test_validation_disagreement_vetoes_a_perfect_fit(self):
        changed = ReviewPolicy.fit(self.app, self.ref, crossed(reverse=True), reproject=True)
        s, _, _, _ = self.sample()
        s.challenge(limits=REVIEW)
        report = changed.reproject(s)
        self.assertEqual(report.status, "inconsistent")
        # Training fits exactly. The validation grid is offset by .01, so
        # two marginal strips also move across the frozen cuts.
        self.assertEqual(report.tables["joint"].validation_loss, 50/64)
        self.assertGreater(report.tables["joint"].validation_loss, report.tables["path"].validation_loss)
        self.assertEqual(report.risk, .5)
        self.assertEqual(report.control, report.selected)

    def test_known_input_is_not_a_new_independent_confirmation(self):
        s, reader, _, _ = self.sample()
        plan = self.policy.prepare([s]).plan(1)
        before = self.policy.reproject(s)
        self.assertEqual(self.policy.prepare([s]).plan(1).to_dict(), plan.to_dict())
        self.assertEqual(before.risk, .5)
        self.assertEqual(reader.call_count, 1)
        self.assertFalse(plan.selected)

    def test_a_review_warning_is_not_cancelled_by_refitting(self):
        s, reader, _, _ = self.sample(b=.98)
        check = s.challenge(limits=REVIEW)
        self.assertTrue(check.warning)
        self.assertEqual(self.policy.reproject(s).status, "already_flagged")
        self.assertEqual(reader.call_count, 2)

    def test_failed_or_invalidated_evidence_cannot_be_backfilled(self):
        for obs, status in ((Observation("unknown"), "incomplete_review"),
                            (Observation("conflict", source="file"), "not_applicable"),
                            (Observation("outside", source="file"), "not_applicable")):
            s, reader, _, _ = self.sample(b=obs)
            s.challenge(limits=REVIEW)
            self.assertEqual(self.policy.reproject(s).status, status)
            self.assertEqual(reader.call_count, 2)

    def test_samples_and_policies_are_bound_to_their_own_history(self):
        s, _, _, _ = self.sample(subject=crossed()[0].uid)
        with self.assertRaises(ValueError):
            self.policy.reproject(s)
        s, _, _, _ = self.sample(a=.75)
        self.assertEqual(self.policy.reproject(s).status, "unseen_path")
        s.investigate(Contrast(self.ref.schema, self.ref.records))
        with self.assertRaises(ValueError):
            self.policy.reproject(s)
        with self.assertRaises(ValueError):
            self.policy.reproject(domain(self.ref.schema).session())
        with self.assertRaises(TypeError):
            self.policy.reproject({})
        off = ReviewPolicy.fit(self.app, self.ref, [])
        self.assertEqual(off.reproject(s).status, "disabled")

    def test_a_fitted_model_is_stable_under_calibration_row_reordering(self):
        other = ReviewPolicy.fit(self.app, self.ref, reversed(crossed()), scope="auto", reproject=True)
        s, _, _, _ = self.sample()
        s.challenge(limits=REVIEW)
        self.assertEqual(self.policy.reproject(s), other.reproject(s))

    def test_before_and_after_share_the_exact_same_original_reads(self):
        held = [Record("u", dict(a=.155, b=.155), "A"), Record("v", dict(a=.155, b=.415), "B")]
        cases = [replay(self.app, self.ref, self.policy, r.uid, r.fields) for r in held]
        before, after = (score(cases, held, p) for p in ("before", "after"))
        self.assertEqual(before["metrics"]["selected"]["brier"], .25)
        self.assertEqual(after["metrics"]["selected"]["brier"], 0)
        self.assertEqual(after["largest_joint"]["test_counts"], [1, 1, 0, 0])
        self.assertEqual(after["largest_joint"]["test_errors"], [0, 1, 0, 0])
        self.assertEqual((after["joint_paths"], after["joint_errors"]), (1, 1))
        self.assertEqual([r[1:3] for r in cases], [(1, 1), (1, 1)])


class FitTests(TestCase):
    def setUp(self):
        self.terms = tuple((i, Projection("cut", k, threshold=2), "sample")
                           for i, k in enumerate("ab", 1))
        self.rows = [((a, b), a != b) for a, b in product((0, 1), repeat=2) for _ in range(5)]

    def test_a_better_single_cut_beats_more_complex_ties(self):
        rows = [(v, bool(v[0])) for v, _ in self.rows]
        model = _fit(self.terms, rows, rows, 4, 10)
        self.assertEqual((model.selected, model.control), ("single", "single"))
        self.assertEqual(model.tables["single"].validation_loss, 0)

    def test_two_additive_effects_do_not_require_interaction(self):
        rows = [((a, b), i < (a+b)*3) for a, b in product((0, 1), repeat=2) for i in range(6)]
        model = _fit(self.terms, rows, rows, 4, 10)
        self.assertEqual(model.selected, "additive")
        self.assertEqual(model.tables["additive"].probabilities, (0, .5, .5, 1))
        self.assertEqual(model.tables["joint"].validation_loss, model.tables["matched"].validation_loss)

    def test_consistent_direction_alone_does_not_justify_the_extra_term(self):
        weaker = [(v, y if i % 5 < 3 else not y) for i, (v, y) in enumerate(self.rows)]
        model = _fit(self.terms, self.rows, weaker, 4, 10)
        self.assertEqual((model.status, model.selected), ("no_gain", "path"))

    def test_no_extra_distinction_if_input_vectors_are_identical(self):
        same = [((0, 0), x) for _, x in self.rows]
        model = _fit(self.terms, same, same, 4, 10)
        self.assertEqual((model.selected, model.candidates), ("path", 0))
        self.assertEqual(model.tables["path"].probabilities, (.5,))

    def test_shared_inputs_and_different_scopes_cannot_seed_a_pair(self):
        for p, scope in ((self.terms[0][1], "sample"), (self.terms[1][1], "other")):
            terms = self.terms[:1] + ((2, p, scope),)
            model = _fit(terms, self.rows, self.rows, 4, 10)
            self.assertEqual(model.status, "no_pair")
            self.assertNotIn("joint", model.tables)

    def test_a_missing_cell_and_an_incomplete_search_are_distinct(self):
        model = _fit(self.terms, self.rows, self.rows[:-5], 4, 10)
        self.assertEqual(model.status, "sparse_validation")
        self.assertNotIn("joint", model.tables)
        short = _fit(self.terms, self.rows[:3], self.rows, 4, 10)
        self.assertEqual((short.status, short.selected), ("insufficient_support", None))
        interrupted = _fit(self.terms, self.rows, self.rows, 4, 1)
        self.assertEqual((interrupted.status, interrupted.candidates), ("search_limit", 1))
        self.assertEqual(tuple(interrupted.tables), ("path",))

    def test_bounded_additive_fit_against_all_quarter_grid_controls(self):
        grid = [Fraction(k, 4) for k in range(5)]
        controls = [v for v in product(grid, repeat=4) if _difference(v) == 0]
        for counts in ((4, 4, 4, 4), (2, 4, 16, 8)):
            for y in product((0, 1), repeat=4):
                errors = tuple(n*b for n, b in zip(counts, y))
                rates = _additive(counts, tuple(map(Fraction, y)))
                self.assertEqual(_difference(rates), 0)
                self.assertTrue(all(0 <= p <= 1 for p in rates))
                self.assertLessEqual(_loss(counts, errors, rates),
                                     min(_loss(counts, errors, q) for q in controls))

    def test_pairs_do_not_cross_paths_and_ties_count_half(self):
        result = _paired({"p": {.2: [2, 1], .8: [1, 2]}, "q": {.1: [2, 0]}})
        self.assertEqual(result, dict(pairs=9, win=4, tie=4, lose=1, concordance=.6666667))
        self.assertIsNone(_paired({})["concordance"])

    def test_signed_splits_and_fresh_tables_are_disjoint(self):
        self.assertEqual(Counter(partition(r.uid) for r in crossed()), {0: 64, 1: 64})
        for key, size in (("magic", 10), ("digits", 16)):
            schema, train, calibration, held, _ = split(key)
            self.assertEqual(len(schema.fields), size)
            rows = train + calibration + held
            self.assertEqual(len({tuple(r.fields.values()) for r in rows}), len(rows))
            self.assertEqual(len({r.uid for r in rows}), len(rows))

    def test_language_model_extracts_only_old_measurements(self):
        def extract(req):
            (source, text), = req["documents"].items()
            self.assertNotIn("group", text)
            value, = re.findall(r"记录值为 (.*?)。", text)
            return dict(axis=req["axis"], status="known", source=source, quote=text, value=value)

        client = Mock(side_effect=extract, last_total_tokens=1)
        trials = paired_trial(client)
        self.assertEqual(client.call_count, 4)
        self.assertEqual(trials["trials"], paired_trial()["trials"])
        self.assertEqual(sum(x["extra"] for x in trials["trials"]), 0)
