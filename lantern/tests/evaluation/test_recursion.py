"""The same evidence may be projected repeatedly, without gaining independent votes."""

from dataclasses import replace
from fractions import Fraction as F
from itertools import permutations, product
import json
import unittest
from unittest.mock import Mock

from lantern import Projection, ReviewPolicy, Task
from lantern.studies.budget_study import REVIEW, _begin
from lantern.framework import Observation, Recut, RelationAxis, RiskTable
from lantern.framework.evaluation.interaction import _advantage, _fit, _without_highest
from lantern.framework.evaluation.relations import contrast, direction_margin, signs
from lantern.studies.interaction_study import replay
from lantern.studies.recursion_study import cube, paired_trial, score


def terms(k):
    return tuple((i+1, Projection("cut", f"x{i}", threshold=2), "sample") for i in range(k))


def grid(k, n, errors):
    return [(bits, i < e) for bits, e in zip(product((0, 1), repeat=k), errors, strict=True)
            for i in range(n)]


def parity(k):
    return grid(k, 6, [6*(i.bit_count() % 2) for i in range(2**k)])


class TestRelations(unittest.TestCase):
    def test_noncontiguous_numbers_conditioned_on_the_remaining_questions(self):
        cuts = tuple(Recut(2*i, p, 0) for i, p, _ in terms(3))
        t = RiskTable(cuts, (8,)*8, (0, 8, 8, 0, 8, 0, 0, 8), (7,)*8, (0,)*8, (.5,)*8, .25)
        axis = t.relation()
        self.assertIsInstance(axis, RelationAxis)
        self.assertEqual(axis.inputs, ("x0", "x1", "x2"))
        self.assertEqual(axis.values, (0, 1, 1, 0, 1, 0, 0, 1))
        pair = axis.project(4).project(2)
        self.assertEqual(pair.projected, (4, 2))
        self.assertEqual(pair.remaining, (6,))
        self.assertEqual(pair.values, (-2, 2))
        self.assertEqual(pair.cuts, cuts)
        self.assertNotIn("_exact", json.dumps(pair.to_dict()))
        self.assertEqual(pair.project(6).values, (4,))
        self.assertEqual(t.relation("validation").project(2).values, (0,)*4)
        self.assertEqual(axis.projected, ())
        for q in (0, 1, 4, 6., True):
            with self.assertRaises(ValueError):
                pair.project(q)
        with self.assertRaises(ValueError):
            t.relation("held")
        # Invalid aggregate tables are rejected at construction, not deferred
        # to a later relation/planning call.
        for changes in (dict(cuts=(cuts[0],)*3), dict(fit_counts=(0,)*8),
                        dict(fit_errors=(9,)*8), dict(fit_errors=(1,))):
            with self.assertRaises(ValueError):
                replace(t, **changes)

    def test_every_order_and_intermediate_value_agree_with_direct_sums(self):
        for k in (3, 4, 5):
            cuts = tuple(Recut(i, p, 0) for i, p, _ in terms(k))
            counts = tuple(13+i for i in range(2**k))
            errors = tuple((7*i+3) % n for i, n in enumerate(counts))
            t = RiskTable(cuts, counts, errors, counts, errors, (), 0.)
            originals = list(zip(product((0, 1), repeat=k), map(F, errors, counts)))
            outcomes = set()
            for order in permutations(range(1, k+1)):
                axis = t.relation()
                for q in order:
                    axis = axis.project(q)
                    expected = [F(0)] * 2**len(axis.remaining)
                    for bits, value in originals:
                        offset = 0
                        for r in axis.remaining:
                            offset = 2*offset+bits[r-1]
                        negative = sum(1-bits[i-1] for i in axis.projected) % 2
                        expected[offset] += -value if negative else value
                    self.assertEqual(axis.values, tuple(map(float, expected)))
                outcomes.add(axis.values)
            self.assertEqual(len(outcomes), 1)

    def test_a_final_zero_can_be_expanded_only_with_its_original_evidence(self):
        cuts = tuple(Recut(i, p, 0) for i, p, _ in terms(3))
        t = RiskTable(cuts, (8,)*8, (0, 0, 8, 8, 8, 8, 0, 0), (8,)*8, (4,)*8, (.5,)*8, .25)
        x, y = (t.relation(s).project(1).project(2).project(3) for s in ("fit", "validation"))
        self.assertEqual(x.values, y.values)
        self.assertEqual(x.trace()[-2].values, (-2, -2))
        self.assertEqual(y.trace()[-2].values, (0, 0))
        self.assertEqual(x.trace()[0].project(3).project(1).project(2).values, (0,))
        self.assertEqual(x.trace()[-1], x)
        summary = x.to_dict()
        self.assertEqual(tuple(summary["errors"]), t.fit_errors)
        self.assertEqual(tuple(summary["counts"]), t.fit_counts)
        self.assertNotIn("_parent", summary)

    def test_worst_direction_matches_exhaustive_single_deletions(self):
        sizes = (8, 11, 4, 13, 9, 7, 5, 10)
        for wrong in ((8, 7, 3, 0, 4, 2, 5, 9), (1, 2, 2, 7, 6, 7, 5, 1), (0,)*7+(1,)):
            origin = contrast(tuple(map(F, wrong, sizes)))
            values = []
            for i, (n, e) in enumerate(zip(sizes, wrong)):
                for j in range(n):
                    rates = list(map(F, wrong, sizes))
                    rates[i] = F(e-(j < e), n-1)
                    values.append(contrast(rates)*(1 if origin > 0 else -1))
            self.assertEqual(direction_margin(sizes, wrong), min(values))
        self.assertIsNone(direction_margin((1, 2), (0, 2)))

    def test_zero_highest_order_bounded_control_is_the_weighted_minimum(self):
        for k in (3, 4, 5):
            counts = tuple(4+i*i for i in range(2**k))
            coefs = signs(len(counts))
            for direction in (-1, 1):
                rates = tuple(F(int(c == direction)) for c in coefs)
                bounded = _without_highest(counts, rates)
                self.assertEqual(contrast(bounded), 0)
                self.assertTrue(all(0 <= p <= 1 for p in bounded))
                self.assertTrue(any(p in (0, 1) for p in bounded))
                # All free coordinates share one multiplier. Its clipped solution
                # must reproduce the entire constrained optimum.
                multipliers = {c*n*(r-p) for c, n, r, p in zip(coefs, counts, rates, bounded) if 0 < p < 1}
                self.assertEqual(len(multipliers), 1)
                shift = multipliers.pop()
                self.assertEqual(bounded, tuple(max(0, min(1, r-c*shift/n))
                                                for c, n, r in zip(coefs, counts, rates)))

    def test_loss_margin_matches_direct_deletions_for_each_competitor(self):
        rows = [((i % 2,), int(i % 3 == 0)) for i in range(13)]
        cuts = (Recut(1, terms(1)[0][1], 0),)
        candidate = cuts, (F(1, 3), F(2, 5))
        controls = [(cuts, (p, p)) for p in (F(1, 5), F(1, 2), F(3, 4))]
        diffs = [sum((ps[x]-y)**2 - (candidate[1][x]-y)**2
                     for j, ((x,), y) in enumerate(rows) if j != i)/(len(rows)-1)
                 for _, ps in controls for i in range(len(rows))]
        self.assertEqual(_advantage(candidate, controls, rows), min(diffs))


class TestSearch(unittest.TestCase):
    def test_pure_higher_order_survives_lower_order_silence(self):
        for k in (3, 4, 5):
            rows = parity(k)
            base = _fit(terms(k), rows, rows, 4, 10000)
            self.assertEqual(base.selected, "path")
            fit = _fit(terms(k), rows, rows, 4, 10000, max_order=k)
            self.assertEqual(fit.selected, f"order_{k}")
            self.assertEqual(fit.base, base.selected)
            self.assertEqual(fit.candidates, 2**k-1)
            self.assertEqual(fit.levels[-1].candidates, 1)
            self.assertEqual(fit.levels[-1].fit_delta, (-1)**(k+1)*2**(k-1))
            self.assertEqual(fit.levels[-1].min_advantage, .25)
            self.assertEqual(fit.tables[f"matched_{k}"].probabilities, (.5,)*2**k)
            self.assertEqual(fit.tables[fit.selected].validation_loss, 0)

    def test_no_gain_from_reattributing_a_lower_order_effect(self):
        rows = [(x, x[0] != x[1]) for x, _ in parity(3)]
        fit = _fit(terms(3), rows, rows, 4, 10, 3)
        self.assertEqual(fit.selected, "joint")
        self.assertEqual(fit.levels[0].fit_delta, 0)
        self.assertEqual(fit.tables["order_3"].probabilities, fit.tables["matched_3"].probabilities)

    def test_too_few_cells_missing_validation_and_scope(self):
        rows = parity(3)
        small = _fit(terms(3), rows, rows[:31], 4, 10, 3)
        self.assertEqual(small.levels[0].status, "insufficient_cells")
        sparse = _fit(terms(3), rows, rows[5:], 4, 10, 3)
        self.assertEqual(sparse.levels[0].status, "sparse_validation")
        for p, scope in ((terms(3)[0][1], "sample"), (terms(3)[2][1], "other")):
            inputs = terms(2) + ((3, p, scope),)
            fit = _fit(inputs, rows, rows, 4, 10, 3)
            self.assertEqual((fit.levels[0].status, fit.levels[0].candidates), ("no_grid", 0))

    def test_no_nominations_from_a_partially_searched_order(self):
        rows = [(x, sum(x[:3]) % 2) for x, _ in parity(4)]
        interrupted = _fit(terms(4), rows, rows, 4, 11, 4)
        self.assertEqual(interrupted.candidates, 11)
        self.assertEqual(interrupted.levels[0].status, "search_limit")
        self.assertNotIn("order_3", interrupted.tables)
        complete = _fit(terms(4), rows, rows, 4, 14, 4)
        self.assertEqual(complete.selected, "order_3")
        self.assertEqual(complete.levels[-1].status, "search_limit")
        self.assertEqual(complete.candidates, 14)

    def test_fragile_direction_and_gain_fail_separately(self):
        single = grid(3, 4, [0]*7+[1])
        fit = _fit(terms(3), single, single, 4, 10, 3)
        self.assertEqual(fit.levels[0].status, "fragile_direction")
        self.assertEqual(fit.levels[0].min_direction, 0)
        train = grid(3, 10, [5+c for c in signs(8)])
        validation = grid(3, 12, [6+c*(i < 5) for i, c in enumerate(signs(8))])
        fit = _fit(terms(3), train, validation, 4, 10, 3)
        self.assertEqual(fit.levels[0].status, "fragile_gain")
        self.assertGreater(fit.levels[0].min_direction, 0)
        self.assertLess(fit.levels[0].min_advantage, 0)
        self.assertLess(fit.tables["order_3"].validation_loss, fit.tables["matched_3"].validation_loss)
        self.assertEqual(fit.selected, fit.base)


class TestPolicy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app, cls.ref, cls.rows = cube()
        cls.policy = ReviewPolicy.fit(cls.app, cls.ref, cls.rows, scope="auto", reproject=True, max_order=4)

    def test_reprojection_uses_only_the_recorded_path(self):
        reader = Mock(side_effect=lambda _, axis: Observation("known", .315 if axis.key == "c" else .115, "s"))
        s, vote = _begin(self.app, self.ref, "private", reader)
        before = self.policy.reproject(s)
        self.assertEqual((before.risk, before.levels, reader.call_count), (.5, (), 2))
        check = s.challenge(limits=REVIEW, scope="auto")
        self.assertFalse(check.warning)
        reader.side_effect = self.fail
        after = self.policy.reproject(s)
        self.assertEqual((after.risk, after.selected, after.base), (1, "order_3", "path"))
        self.assertEqual((vote.majority, after.spent, reader.call_count), ("A", 0, 3))
        self.assertEqual(after.tables["order_3"].fit_counts, (8,)*8)
        self.assertEqual(after, self.policy.reproject(s))
        self.assertNotIn("private", json.dumps(after.to_dict()))
        self.assertEqual(s.distill().status, "empty")
        s.ask(Task("private", ("group",)))
        self.assertEqual(self.policy.reproject(s).status, "not_applicable")

    def test_reverse_is_rejected_even_if_training_has_zero_loss(self):
        app, ref, rows = cube(reverse=True)
        policy = ReviewPolicy.fit(app, ref, rows, scope="auto", reproject=True, max_order=3)
        case = replay(app, ref, policy, "x", dict(a=.11, b=.11, c=.31))
        report = case[-1]
        self.assertEqual(report.levels[0].status, "inconsistent")
        self.assertEqual((report.levels[0].fit_delta, report.levels[0].validation_delta), (4, -4))
        self.assertEqual(report.risk, .5)

    def test_default_opt_in_and_validation(self):
        for v in (None, False, 1, 3., "4"):
            with self.assertRaises(ValueError):
                ReviewPolicy.fit(self.app, self.ref, self.rows, reproject=True, max_order=v)
        with self.assertRaises(ValueError):
            ReviewPolicy.fit(self.app, self.ref, self.rows, max_order=3)
        plain = ReviewPolicy.fit(self.app, self.ref, self.rows, reproject=True, scope="auto")
        report = replay(self.app, self.ref, plain, "x", dict(a=.115, b=.115, c=.315))[-1]
        self.assertEqual((report.risk, report.levels), (.5, ()))
        self.assertNotIn("levels", report.to_dict())

    def test_paired_reading_and_scoring_count_paths_once(self):
        result = paired_trial()
        self.assertEqual([x["after"]["order_3"] for x in result["trials"]], [0, 1])
        self.assertEqual(len(result["calls"]), 6)
        fields = [dict(a=.115, b=.115, c=c) for c in (.115, .315)]
        cases = [replay(self.app, self.ref, self.policy, f"new{i}", x) for i, x in enumerate(fields)]
        held = [replace(r, label=y) for r, y in zip(self.rows, "AB")]
        stats = score(cases, held, "after")
        self.assertEqual((stats["activated"], stats["activated_paths"]), (2, 1))
        self.assertEqual(stats["levels"][0]["candidates"], 27)
        self.assertEqual((stats["metrics"]["baseline"], stats["metrics"]["selected"]), (.25, 0))


if __name__ == "__main__":
    unittest.main()
