from dataclasses import replace
from unittest import TestCase

from lantern.studies.balance_study import evaluate, study
from lantern.discovery import Projection
from lantern.studies.intersection import SIGNS, SYMMETRY_SCHEMA, direction_axis, samples
from lantern.discrete.selection import balance
from lantern.studies.study import INITIAL, TICKET_SCHEMA, tickets


class BalanceTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.train = tickets(2022)
        cls.dev = tickets(2023)
        cls.result = balance(cls.train, cls.dev, TICKET_SCHEMA, INITIAL, max_axes=5, max_fields=4)

    def test_prunes_initial_axis_and_crosses_flat_steps(self):
        result = self.result
        self.assertEqual([l.validation.correct for l in result.levels], [48, 48, 56, 56, 64, 64])
        self.assertEqual([l.dimensions for l in result.frontier], [0, 2, 4])
        self.assertEqual([l.evaluated for l in result.levels], [1, 5, 10, 10, 5, 1])
        self.assertEqual(result.model.projections,
                         INITIAL[:3] + (Projection("before", "到店日", "截止日"),))
        self.assertTrue(all(len(result.model.predict(row.fields).trace) <= 3 for row in self.dev))
        self.assertEqual(result.model.score(tickets(2024)).correct, 64)

    def test_inclusive_tolerance_is_relative_to_the_peak(self):
        for pp, expected in ((0, 4), (12.4999, 4), (12.5, 2), (24.99, 2), (25, 0), (100, 0)):
            self.assertEqual(self.result.choose(loss_pp=pp).dimensions, expected)
        for bad in (-1, 101, float("nan"), True, "2"):
            with self.assertRaises(ValueError):
                self.result.choose(loss_pp=bad)

    def test_joint_value_survives_zero_marginal_gain(self):
        train = samples("a", (-4, -2, 2, 4), (-3, -1, 1, 3))
        dev = samples("b", (-8, -6, 6, 8), (-4, -2, 2, 4))
        raw = balance(train, dev, SYMMETRY_SCHEMA, SIGNS, relations=False, budget=2)
        self.assertEqual(raw.model.projections, SIGNS)
        self.assertEqual([l.dimensions for l in raw.frontier], [0, 2])
        combined = balance(train, dev, SYMMETRY_SCHEMA, SIGNS, budget=2)
        self.assertEqual(combined.model.projections, (direction_axis(),))
        chosen = combined.choose()
        self.assertEqual((chosen.validation.correct, chosen.validation.questions,
                          chosen.validation.fields), (16, 16, 32))
        self.assertEqual(chosen.model.grounding[direction_axis()].principle.key, "orientation")
        limited = balance(train, dev, SYMMETRY_SCHEMA, SIGNS, max_fields=1)
        self.assertEqual(limited.choose().dimensions, 0)

    def test_validation_labels_cannot_change_the_candidate_pool(self):
        train = samples("train", (-4, -2, 2, 4), (-3, -1, 1, 3))
        dev = samples("val", (-8, -6, 6, 8), (-4, -2, 2, 4))
        other = [replace(row, label="正功") for row in dev]
        original = balance(train, dev, SYMMETRY_SCHEMA)
        changed = balance(train, other, SYMMETRY_SCHEMA)
        self.assertEqual(original.candidates, changed.candidates)
        self.assertEqual(original.choose().dimensions, 1)
        self.assertEqual(changed.choose().dimensions, 0)

    def test_pool_is_grounded_and_deduplicated(self):
        result = balance(self.train, self.dev, TICKET_SCHEMA, INITIAL * 2)
        self.assertEqual(len(result.candidates), 5)
        bad = Projection("is", "门店", threshold="北街")
        self.assertNotIn(bad, result.candidates)
        with self.assertRaises(ValueError):
            balance(self.train, self.dev, TICKET_SCHEMA, (bad,))
        with self.assertRaises(ValueError):
            balance(self.train, self.dev, dict(TICKET_SCHEMA))

    def test_empty_model_is_a_real_option(self):
        for limits in (dict(max_axes=0), dict(budget=0), dict(max_fields=0)):
            result = balance(self.train, self.dev, TICKET_SCHEMA, INITIAL, **limits)
            self.assertEqual(result.model.projections, ())
            self.assertEqual(result.choose().validation.questions, 0)
            self.assertEqual(result.choose().validation.fields, 0)

    def test_bad_limits_and_overlapping_samples(self):
        for kwargs in (dict(max_axes=-1), dict(passes=0), dict(support=0),
                       dict(budget=True), dict(max_fields=-1)):
            with self.assertRaises(ValueError):
                balance(self.train, self.dev, TICKET_SCHEMA, **kwargs)
        with self.assertRaises(ValueError):
            balance(self.train, self.train, TICKET_SCHEMA)
        with self.assertRaises(ValueError):
            evaluate(self.train, self.dev, self.dev, TICKET_SCHEMA)

    def test_test_labels_do_not_select_the_model(self):
        test = tickets(2024)
        altered = [replace(r, label="其他") for r in test]
        result = study("面票", TICKET_SCHEMA, [(self.train, self.dev, t) for t in (test, altered)],
                       initial=INITIAL, max_axes=5, max_fields=4)
        a, b = result["splits"]
        self.assertEqual(a["levels"], b["levels"])
        self.assertEqual(result["totals"][0]["dimensions"], [4, 4])
        self.assertEqual(a["tests"][0]["score"]["correct"], 64)
        self.assertEqual(b["tests"][0]["score"]["correct"], 0)
