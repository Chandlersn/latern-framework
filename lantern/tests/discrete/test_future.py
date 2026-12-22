from collections import Counter
from fractions import Fraction
from functools import lru_cache
from itertools import combinations, product
from math import inf
from random import Random
from unittest import TestCase

from lantern.discrete.future import ThresholdSpace
from lantern.studies.future_study import POINTS, SHAPE_TARGETS, _columns, measurements, run
from lantern.discrete.separation import QuestionBank
from lantern.studies.transfer_study import fit, partitions


def assignments(n, prefix=()):
    """Enumerate every unlabelled set partition, including interleaved classes."""
    if len(prefix) == n:
        yield prefix
        return
    for code in range(max(prefix, default=-1)+2):
        yield from assignments(n, prefix+(code,))


def brute(points, weights, required, contiguous, preserve=None):
    best = {}
    for codes in assignments(len(points)):
        groups = [tuple(x for x, i in zip(points, codes) if i == j) for j in range(max(codes)+1)]
        if contiguous and any(len(g) != max(g)-min(g)+1 for g in groups):
            continue
        if preserve and any(len({preserve.encode(x) for x in g}) > 1 for g in groups):
            continue
        lost = {}
        for t in points:
            lost[t] = sum(sum(weights[x] for x in g) for g in groups
                          if len({(x > t) - (x < t) for x in g}) > 1)
        # Even zero-weight gaps must answer every required comparison.
        if any(len({(x > t) - (x < t) for x in g}) > 1 for t in required for g in groups):
            continue
        worst = max(lost.values())
        best[len(groups)] = min(worst, best.get(len(groups), worst))
    return best


class ThresholdTests(TestCase):
    def check_all(self, values, points, required, finite, preserve=None):
        space = ThresholdSpace(values, required, finite=finite, preserve=preserve)
        for contiguous in (False, True):
            expected = brute(points, Counter(values), required, contiguous, preserve)
            for k in range(1, len(points)+1):
                feasible = [(v, n) for n, v in expected.items() if n <= k]
                if not feasible:
                    with self.assertRaises(ValueError):
                        space.fit(k, contiguous=contiguous)
                    continue
                book = space.fit(k, contiguous=contiguous)
                self.assertEqual((book.burden(values).worst, book.states), min(feasible))
                if preserve:
                    book.collapse(preserve)
                for x, t in product(points, repeat=2):
                    code = book.encode(x)
                    result = book.compare(code, t)
                    if t in required:
                        self.assertIsNotNone(result)
                    self.assertEqual(book.compare(code, t, lambda: x), (x > t) - (x < t))

    def test_discrete_search_against_all_partitions(self):
        for weights in ((1, 2, 1, 3, 2), (3, 1, 8, 1, 2), (1, 1, 1, 1, 1)):
            points = range(1, 6)
            values = [x for x, weight in zip(points, weights) for _ in range(weight)]
            self.check_all(values, points, (), True)
            self.check_all(values, points, (3,), True)

    def test_full_positive_range_including_empty_gaps(self):
        # Odd points represent all four nonempty gaps around the observations.
        for required in ((), (4,)):
            self.check_all([2, 4, 4, 4, 6], range(1, 8), required, False)
        old = ThresholdSpace([2, 4, 4, 6], (4,)).fit(3)
        self.check_all([2, 4, 6], range(1, 8), (), False, old)
        unseen = ThresholdSpace([2], (4,)).at_most(0)
        self.assertEqual(unseen.compare(unseen.encode(2), 2), 0)
        self.assertIsNone(unseen.compare(unseen.encode(3), 3))
        self.assertIsNone(unseen.compare(unseen.encode(1000), 1000))

    def test_frequent_exception_can_beat_contiguous_splits(self):
        values = [1, 2, 2, 2, 2, 2, 3]
        space = ThresholdSpace(values, finite=True)
        book = space.fit(2)
        self.assertEqual(book.encode(1), book.encode(3))
        self.assertEqual(book.compare(book.encode(2), 2, self.fail), 0)
        self.assertEqual(book.burden(values).worst, 2)
        self.assertEqual(space.fit(2, contiguous=True).burden(values).worst, 6)
        self.check_all(values, range(1, 4), (), True, book)

    def test_evidence_missing_or_incompatible(self):
        book = ThresholdSpace([1, 2, 3], (3,), finite=True).fit(2)
        code = book.encode(1)
        self.assertIsNone(book.compare(code, 1))
        self.assertIsNone(book.compare(code, 1, lambda: None))
        self.assertEqual(book.compare(code, 1, lambda: 2), 1)
        self.assertEqual(book.compare(code, 3, self.fail), -1)
        with self.assertRaises(ValueError):
            book.compare(code, 1, lambda: 3)
        for v in (0, -1, True, 1.5, 4):
            with self.assertRaises(ValueError):
                book.encode(v)
        with self.assertRaises(ValueError):
            book.compare(False, 1)
        with self.assertRaises(ValueError):
            ThresholdSpace([1, 2, 3], preserve=book)
        with self.assertRaises(ValueError):
            ThresholdSpace([1, 2, 3]).fit(0)

    def test_preserving_unobserved_boundaries(self):
        first = ThresholdSpace([1, 4, 6], (3,)).fit(4)
        next_book = ThresholdSpace([2, 5, 7], preserve=first).fit(8)
        mapping = next_book.collapse(first)
        for i in range(1, 61):
            x = Fraction(i, 5)
            self.assertEqual(mapping[next_book.encode(x)], first.encode(x))
        with self.assertRaises(ValueError):
            ThresholdSpace([2, 5, 7]).fit(1).collapse(first)


def all_trees(rows, columns):
    """Independent brute-force triples of depth, total visits and question set."""
    if len(rows) == 1:
        yield 0, 0, frozenset()
        return
    for k, answers in columns.items():
        groups = {}
        for i in rows:
            groups.setdefault(answers[i], []).append(i)
        if len(groups) < 2:
            continue
        for parts in product(*(all_trees(g, columns) for g in groups.values())):
            yield (1+max(p[0] for p in parts), len(rows)+sum(p[1] for p in parts),
                   frozenset([k]).union(*(p[2] for p in parts)))


def covering_sets(requirements, available, count, chosen=frozenset()):
    """All sets of exactly count additional questions, without cost pruning."""
    if not requirements:
        for tail in combinations(available, count):
            yield chosen.union(tail)
    elif count:
        options = min((clause & available for clause in requirements), key=len)
        for i in sorted(options):
            available = available - {i}
            rest = [s for s in requirements if i not in s]
            yield from covering_sets(rest, available, count-1, chosen | {i})


def independent_cost(bank, questions, depth):
    """Optimize one fixed pool directly, with no cross-pool bounds or reuse."""
    splits = [tuple(mask for _, mask in bank.parts[i]) for i in sorted(questions)]

    @lru_cache(None)
    def price(rows, d):
        size = rows.bit_count()
        if size == 1:
            return 0
        if size > 3**d:
            return inf
        best = inf
        for masks in splits:
            groups = [rows & mask for mask in masks if rows & mask]
            if len(groups) == 1:
                continue
            spent = size
            for child in sorted(groups, key=int.bit_count, reverse=True):
                spent += price(child, d-1)
                if spent >= best:
                    break
            else:
                best = spent
        return best

    result = price((1 << bank.size)-1, depth)
    price.cache_clear()
    return result


class IdentificationTests(TestCase):
    def test_cost_curve_against_independent_exhaustive_search(self):
        rng = Random(701)
        for n in (4, 5, 6):
            for _ in range(12):
                rows = rng.sample(list(product("01", repeat=5)), n)
                columns = {str(i): c for i, c in enumerate(dict.fromkeys(zip(*rows)))}
                bank = QuestionBank(columns)
                result = bank.frontier()
                trees = list(all_trees(range(n), columns))
                depth = min(d for d, _, _ in trees)
                self.assertEqual(result.depth, depth)
                exact = {}
                for d, cost, pool in trees:
                    if d == depth:
                        exact[pool] = min(exact.get(pool, cost), cost)
                expected, previous = [], None
                for k in sorted(set(map(len, exact))):
                    value = min(c for pool, c in exact.items() if len(pool) == k)
                    if previous is None or value < previous:
                        expected.append((k, value))
                        previous = value
                self.assertEqual([(len(pool), c) for pool, c in result.options], expected)
                for pool, cost in result.options:
                    self.assertEqual(exact[frozenset(pool)], cost)
                k, price = expected[0]
                if k == bank.fixed().questions and k < len(columns):
                    seeds = [s for s in exact if len(s) == k and exact[s] == price]
                    expansion = min(c for s, c in exact.items() if any(len(s-a) <= 1 for a in seeds))
                    self.assertEqual(result.append_one, expansion)
                else:
                    self.assertIsNone(result.append_one)

    def test_fixed_and_adaptive_match_exhaustive_tiny_trees(self):
        for columns in ({"a": "0011", "b": "0101", "c": "0110"},
                        {"a": "01112", "b": "00011", "c": "01000", "d": "01222"}):
            bank = QuestionBank(columns)
            valid = [s for n in range(len(columns)+1) for s in combinations(columns, n)
                     if len(set(zip(*(columns[k] for k in s)))) == bank.size]
            self.assertEqual(set(bank.fixed().solutions), {s for s in valid if len(s) == len(valid[0])})
            choices = list(all_trees(range(bank.size), columns))
            opt = min((d, n, len(q)) for d, n, q in choices)
            best = bank.adaptive()
            self.assertEqual((best.depth, best.total, len(best.pools[0])), opt)
            self.assertEqual(set(map(frozenset, best.pools)),
                             {q for d, n, q in choices if (d, n, len(q)) == opt})
            for i in range(bank.size):
                self.assertEqual(best.root.follow(lambda k: columns[k][i]).row, i)

    def test_indistinguishability_duplicates_and_bad_answers(self):
        with self.assertRaises(ValueError):
            QuestionBank({"a": "11", "b": "00"})
        with self.assertRaises(ValueError):
            QuestionBank({"a": "1", "b": "01"})
        b = QuestionBank({"first": "01", "copy": "01"})
        self.assertEqual(b.names, ("first",))
        root = b.adaptive().root
        self.assertEqual(root.follow(self.fail, budget=0).status, "budget")
        self.assertEqual(root.follow(lambda _: None).status, "unknown")
        self.assertEqual(root.follow(lambda _: "2").status, "conflict")
        leaf = QuestionBank({"a": "1"}).adaptive()
        self.assertEqual(leaf.root.follow(self.fail).row, 0)
        self.assertEqual(leaf.pools, ((),))


class FutureStudyTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = run()

    def test_unknown_threshold_and_record_specific_thresholds(self):
        r = self.report["thresholds"]
        self.assertEqual([r["risks"][k].worst for k in (11, 16, 32)], [28, 9, 4])
        self.assertEqual(r["risks"][16].separate, 75)
        self.assertEqual((r["next"], r["exact"]), (19, 44))
        self.assertEqual(r["halves"][16], (9, 9, 5, 0))

    def test_shift_and_guaranteed_refinement(self):
        r = self.report["ratios"]
        self.assertEqual(r["missing"], {2007: 1, 2008: 0, 2009: 1})
        self.assertEqual([r["risks"][y][16].worst for y in r["risks"]], [14, 19, 18])
        self.assertEqual([r["risks"][2008][k].worst for k in (20, 24)], [12, 14])
        self.assertEqual((r["next"], r["max_groups"]), (29, 9))
        x = measurements(2007)[0]
        old = ThresholdSpace(x, SHAPE_TARGETS).fit(20)
        with self.assertRaises(ValueError):
            ThresholdSpace(x, SHAPE_TARGETS).fit(24).collapse(old)
        for y, plans in r["protected"].items():
            self.assertTrue(all(plan.worst <= r["risks"][y][20].worst for plan in plans.values()))

    def test_complete_identification_and_pool_minimum(self):
        r = self.report["routes"]
        self.assertEqual((r["settings"], r["distinct"]), (55, 38))
        self.assertEqual((r["families"]["右左"], r["families"]["原右左"]), (110, 125))
        self.assertEqual((r["fixed"].questions, len(r["fixed"].solutions)), (17, 10))
        self.assertEqual(r["small"]["total"], 613)
        self.assertEqual(r["curve"].append_one, 608)
        self.assertEqual([(len(s), c) for s, c in r["curve"].options],
                         list(zip(range(17, 24), (613, 599, 595, 594, 593, 592, 591))))
        best = r["best"]
        self.assertEqual((best["depth"], best["total"]), (6, 591))
        self.assertEqual((len(best["pools"]), len(best["pools"][0])), (16, 23))
        self.assertEqual(sum(best["lengths"].values()), len(POINTS))

    def test_every_covering_pool_of_size_17_and_18(self):
        parts = partitions()
        bank = QuestionBank(_columns(fit(parts["train"], parts["validation"])[1]))
        indexes = frozenset(range(len(bank.names)))
        clauses = [frozenset(j for j in indexes if mask & (1 << j)) for mask in bank._constraints()]
        costs = {k: {s: independent_cost(bank, s, 6) for s in covering_sets(clauses, indexes, k)}
                 for k in (17, 18)}
        self.assertEqual((len(costs[17]), len(costs[18])), (10, 784))
        self.assertEqual([min(costs[k].values()) for k in (17, 18)], [613, 599])
        old = [s for s, cost in costs[17].items() if cost == 613]
        self.assertEqual(min(c for s, c in costs[18].items() if any(a <= s for a in old)), 608)
