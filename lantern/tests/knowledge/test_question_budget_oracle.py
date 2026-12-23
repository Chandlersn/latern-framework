"""Exhaust all legal question trees on small tables, including abandoned branches."""

from itertools import product
import unittest

from lantern.framework.knowledge.questioning import budget_question


def _trees(keys, rows, costs, certificates, budget, rounds):
    def visit(indices, read, money, turns):
        if (all(not rows[i][1] for i in indices)
                or all(any(proof <= read for proof in certificates[i]) for i in indices)):
            yield len(indices), 0, None
            return
        yield 0, 0, None
        if not turns:
            return
        for column, key in enumerate(keys):
            if key in read or key not in costs or costs[key] > money:
                continue
            fee = costs[key]
            groups = {}
            for i in indices:
                value = rows[i][0][column]
                groups.setdefault((type(value), repr(value)), []).append(i)
            # Enumerate every combination of child strategies, including
            # suboptimal ones. Each child inherits one path's remaining budget.
            children = [visit(group, read | {key}, money - fee, turns - 1)
                        for group in groups.values()]
            for branches in product(*children):
                settled = sum(n for n, _, _ in branches)
                total = fee * len(indices) + sum(c for _, c, _ in branches)
                yield settled, total, key

    return visit(range(len(rows)), set(), budget, rounds)


class QuestionBudgetOracleTests(unittest.TestCase):
    def check_table(self, keys, rows, costs, certificates, budget, rounds):
        trees = list(_trees(keys, rows, costs, certificates, budget, rounds))
        best = max((n, -c) for n, c, _ in trees)
        first = {axis for n, c, axis in trees if (n, -c) == best}
        choice = budget_question(keys, rows, costs, certificates, budget, rounds, 10000)
        case = rows, costs, certificates, budget, rounds
        self.assertEqual((choice.settled, -choice.total_cost), best, case)
        self.assertIn(choice.axis, first, case)
        return choice

    def test_all_two_axis_proof_patterns_and_limits(self):
        keys = ("b", "a")
        values = list(product((True, 1), (None, "ok")))
        a, b = frozenset({"a"}), frozenset({"b"})
        # A risk can be unprovable, need one specific reading, need both,
        # or have two alternative proofs. Safe rows never have a certificate.
        kinds = ((False, ()), (True, ()), (True, (a,)), (True, (b,)),
                 (True, (a | b,)), (True, (a, b)))
        fees = {"a": 1, "b": 2}
        schedules = ((fees, 0, 2), (fees, 3, 0), (fees, 1, 2), (fees, 2, 1), (fees, 3, 2),
                     ({"a": 1, "b": 1}, 2, 2), ({"b": 1}, 2, 2), ({}, 3, 2))
        checked = 0
        for pattern in product(kinds, repeat=len(values)):
            rows = [(v, risk) for v, (risk, _) in zip(values, pattern)]
            certificates = [proofs for _, proofs in pattern]
            for costs, budget, rounds in schedules:
                self.check_table(keys, rows, costs, certificates, budget, rounds)
                checked += 1
        self.assertEqual(checked, 10368)

    def test_three_axis_conditional_proofs_and_all_risk_tables(self):
        keys = ("left", "right", "selector")
        costs = dict.fromkeys(keys, 1)
        values = list(product((0, 1), repeat=3))
        checked = 0
        for risks in product((False, True), repeat=len(values)):
            rows = list(zip(values, risks))
            certificates = [(frozenset({"selector", keys[v[2]]}),) if risk else ()
                            for v, risk in rows]
            for limit in (2, 3):
                choice = self.check_table(keys, rows, costs, certificates, limit, limit)
                if all(risks):
                    # Every axis has zero risk-flip pairs. Only selector first
                    # reveals which other reading is needed on each branch.
                    self.assertEqual((choice.axis, choice.settled, choice.total_cost),
                                     ("selector", 8, 16))
                checked += 1
        self.assertEqual(checked, 512)

    def test_singleton_proof_axis_must_still_be_observed_and_paid_for(self):
        keys = ("label", "receipt")
        rows = [(v, True) for v in product((-0.0, 0.0, None), ("only",))]
        proofs = [(frozenset({"receipt"}),) for _ in rows]
        choice = self.check_table(keys, rows, {"label": 1, "receipt": 2}, proofs, 2, 1)
        self.assertEqual((choice.axis, choice.settled, choice.total_cost), ("receipt", 3, 6))
