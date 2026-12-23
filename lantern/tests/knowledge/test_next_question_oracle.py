"""Independent pair-by-pair checks of the finite-domain question ranking."""

from fractions import Fraction
from itertools import combinations, product
import unittest

from lantern.framework.knowledge.questioning import rank_questions


def _enumerate_pairs(keys, rows):
    # Python equality alone merges True with 1 and opposite signed zeros.
    typed = [(tuple((type(v), repr(v)) for v in values), risk) for values, risk in rows]
    pairs = dict.fromkeys(keys, 0)
    for (left, first), (right, second) in combinations(typed, 2):
        if first == second:
            continue
        changed = [key for key, a, b in zip(keys, left, right) if a != b]
        if len(changed) == 1:
            pairs[changed[0]] += 1
    return {k: (pairs[k], len({values[i] for values, _ in typed})) for i, k in enumerate(keys)}


class NextQuestionOracleTests(unittest.TestCase):
    def test_all_risk_tables_and_eligible_axis_subsets(self):
        cases = (
            (("z", "a", "m"), ((False, 0), (None, "x"), (-0.0, 0.0)), (None, 1, 2)),
            (("right", "left"), ((True, 1, None), ("x", "y")), (None, 1, 2, 3)),
            (("fixed", "bit"), ((None,), (0, 1)), (None, 1, 2, 3)),
        )
        checked = 0
        for keys, domains, fees in cases:
            values = list(product(*domains))
            values = values[1::2] + values[::2]  # No row-order assumption.
            for risks in product((False, True), repeat=len(values)):
                rows = list(zip(values, risks))
                oracle = _enumerate_pairs(keys, rows)
                for prices in product(fees, repeat=len(keys)):
                    # An omitted axis still distinguishes rows when counting
                    # pairs, even though it cannot become the next question.
                    costs = {k: c for k, c in zip(keys, prices) if c is not None}
                    expected = [(k, c, *oracle[k]) for k, c in costs.items()]
                    expected.sort(key=lambda t: (-Fraction(t[2], t[3] * t[1]), t[1], t[0]))
                    actual = rank_questions(keys, rows, costs)
                    self.assertIsInstance(actual, tuple)
                    self.assertEqual([(q.axis, q.cost, q.pairs, q.alternatives) for q in actual],
                                     expected, (keys, risks, costs))
                    checked += 1
        self.assertEqual(checked, 8000)

    def test_almost_equal_ratios_do_not_trigger_the_cost_tiebreak(self):
        # z flips four pairs, a flips two. The larger fee is just below
        # double the smaller one, so z wins even when float ratios tie.
        keys = ("z", "a", "b")
        rows = [(v, bool(v[0] ^ (v[1] & v[2]))) for v in product((0, 1), repeat=3)]
        fee = 2 ** 60
        actual = rank_questions(keys, rows, {"z": 2 * fee - 1, "a": fee})
        self.assertEqual([(q.axis, q.pairs) for q in actual], [("z", 4), ("a", 2)])
