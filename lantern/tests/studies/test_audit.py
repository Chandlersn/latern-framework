from dataclasses import replace
from itertools import product
from unittest import TestCase

from lantern.studies.audit_study import MONOTONICITY, change_range, check_orders, compare_routes, frozen_lever, simulate
from lantern.discrete.bounds import Monotone
from lantern.discrete.calibration import Calibrator, OFFSETS, alternatives
from lantern.discrete.field_plan import FieldPlan
from lantern.studies.lever import LEVER


class EvidenceTests(TestCase):
    @classmethod
    def setUpClass(cls):
        model, cls.rows = frozen_lever()
        domains = {k: range(1, 6) for k in LEVER}
        cls.small = FieldPlan(model, domains)
        cls.large = FieldPlan(model, {**domains, "右距": range(1, 13)})
        cls.prior = {"左重": 5, "左距": 4, "右重": 2}

    def test_known_evidence_and_witnesses(self):
        before = self.small.audit(self.prior, minimize=True)
        self.assertEqual(before.conclusion, "L")
        self.assertEqual(before.minimum_sets, (("左重", "左距", "右重"),))
        after = self.large.audit(self.prior, minimize=True)
        self.assertIsNone(after.conclusion)
        self.assertFalse(after.minimum_sets)
        self.assertEqual({o.label: o.count for o in after.outcomes}, {"L": 9, "B": 1, "R": 2})
        for outcome in after.outcomes:
            point = dict(outcome.example)
            self.assertTrue(self.prior.items() <= point.items())
            self.assertEqual(self.large.audit(point).conclusion, outcome.label)
        for field in self.prior:
            self.assertIsNone(self.small.audit({k: v for k, v in self.prior.items() if k != field}).conclusion)

    def test_rechecking_only_charges_new_reads(self):
        self.assertEqual(self.small.read(self.fail, known=self.prior, budget=0).conclusion, "L")
        self.assertIsNone(self.large.read(self.fail, known=self.prior, budget=0).conclusion)
        for x, label in ((9, "L"), (10, "B"), (11, "R")):
            result = self.large.read({"右距": x}.__getitem__, known=self.prior, budget=1)
            self.assertEqual((result.conclusion, result.trace), (label, (("右距", x),)))
        for bad, status in ((6, "outside"), (None, "unknown"), (True, "outside")):
            self.assertEqual(self.small.audit({"右距": bad}).status, status)
            self.assertEqual(self.small.read(self.fail, known={"右距": bad}).status, status)
        with self.assertRaises(KeyError):
            self.small.audit({"未知字段": 3})

    def test_out_of_range_is_invisible_when_the_field_is_not_read(self):
        counts = change_range(self.small, self.large)["counts"]
        self.assertEqual(counts["detected_on_read"] + counts["skipped"], 875)
        self.assertEqual(counts["silent_errors"], 100)
        self.assertEqual(counts["extra_reads"], 147)
        self.assertEqual(counts["correct_after_check"], counts["skipped"])

    def test_order_and_mechanism_are_distinct(self):
        result, replay = check_orders(self.small, self.rows)
        self.assertEqual(result["runs"], 15000)
        self.assertEqual(result["shortest"], {3: 502, 4: 123})
        self.assertEqual(result["adaptive"], {3: 280, 4: 345})
        self.assertEqual(result["outcome_counts"], {1: 460, 2: 60, 3: 105})
        other = compare_routes(self.small, replay)
        self.assertTrue(other["same_sets"])
        self.assertEqual(other["counts"], dict(test=125, decided=92, agreed=92,
                                               correct=92, undecided=33))
        self.assertEqual(other["shared_errors"][2], 4)
        self.assertEqual(replay["2141"]["bound"]["possible"], ("R",))
        self.assertEqual(replay["2141"]["simulation"][2], "B")

    def test_monotone_checks_its_premise(self):
        def fit(rows):
            return Monotone(rows, increasing=("左重", "左距"), decreasing=("右重", "右距"),
                            labels=("R", "B", "L"), basis=MONOTONICITY)
        first = self.rows[0]
        wrong = replace(first, uid="counter", label="L" if first.label != "L" else "R")
        with self.assertRaises(ValueError):
            fit([first, wrong])
        empty = fit([])
        self.assertIsNone(empty.bound(first.fields).conclusion)
        with self.assertRaises(ValueError):
            empty.bound({**first.fields, "左重": float("nan")})


class CalibrationTests(TestCase):
    def test_all_starts_and_an_independent_check(self):
        planner = Calibrator()
        for offset, first in product(range(-3, 4), OFFSETS):
            run = planner.run(lambda point: simulate(point, offset), first=first)
            if offset in OFFSETS:
                self.assertEqual(run.estimate, offset)
                self.assertEqual(run.status, "verified")
                self.assertEqual(run.trace[-1].purpose, "verify")
                self.assertNotIn(run.trace[-1].point, [p.point for p in run.trace[:-1]])
            else:
                self.assertIsNone(run.estimate)
                self.assertEqual(run.status, "conflict")

    def test_do_not_commit_before_verification(self):
        planner = Calibrator()
        early = planner.run(lambda p: simulate(p, 2), budget=1)
        self.assertEqual(early.trace[-1].after, (2,))
        self.assertIsNone(early.estimate)
        self.assertEqual(early.status, "budget")
        self.assertEqual(planner.run(lambda _: None).status, "unknown")
        self.assertEqual(planner.run(lambda _: "L").status, "conflict")
        self.assertEqual(planner.run(self.fail, budget=0).trace, ())
        with self.assertRaises(ValueError):
            planner.run(lambda _: "非法")

    def test_same_prediction_does_not_identify_the_offset(self):
        self.assertEqual(alternatives((5, 4, 2, 4)), {"L": list(OFFSETS)})
        self.assertEqual(alternatives((2, 1, 4, 1)), {"R": [-2, -1, 0, 1], "B": [2]})
