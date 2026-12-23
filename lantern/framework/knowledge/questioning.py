"""Rank live observation axes by single-coordinate changes in a finite risk table."""

from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from functools import cache

from ..contracts import Exportable, scalar_key


@dataclass(frozen=True)
class QuestionScore(Exportable):
    axis: str
    cost: int
    pairs: int
    alternatives: int


def rank_questions(keys, rows, costs):
    """Given a full product of distinct rows, count opposite decisions per fixed context.

    A row is (values, risk). Keep all coordinates for grouping, including
    those unavailable for selection. No live observation enters this function.
    """
    # Constant columns can be numerous, but cannot distinguish two rows.
    varying = {k: i for i, k in enumerate(keys)
               if len({scalar_key(values[i]) for values, _ in rows}) > 1}
    table = [(tuple(scalar_key(values[i]) for i in varying.values()), risk) for values, risk in rows]
    positions = {k: i for i, k in enumerate(varying)}
    scores = []
    for key, cost in costs.items():
        if key not in varying:
            scores.append(QuestionScore(key, cost, 0, 1))
            continue
        i = positions[key]
        groups = defaultdict(int)
        for values, risk in table:
            groups[values[:i] + values[i+1:]] += risk
        size = len(table) // len(groups)
        pairs = sum(n * (size - n) for n in groups.values())
        scores.append(QuestionScore(key, cost, pairs, size))

    # The common factor 2 / number_of_rows does not affect the order.
    def priority(score):
        return -Fraction(score.pairs, score.alternatives * score.cost), score.cost, score.axis

    return tuple(sorted(scores, key=priority))


@dataclass(frozen=True)
class BudgetQuestion(Exportable):
    """Forecast in the finite table. None counts indicate an incomplete search."""
    axis: str | None
    settled: int | None
    total_cost: int | None
    states: int


def budget_question(keys, rows, costs, certificates, budget, rounds, limit):
    """Maximize settled rows, then minimize total real read cost in the model.

    Each certificate is a set of missing observations for one opposing
    derivation. A risk-only branch still needs a complete certificate per row.
    """
    class SearchLimit(Exception):
        pass

    states = 0
    choices = sorted(costs, key=lambda k: (costs[k], k))
    columns = {key: tuple(scalar_key(values[i]) for values, _ in rows)
               for i, key in enumerate(keys) if key in costs}
    if budget is None:
        budget = sum(costs.values())

    @cache
    def solve(group, asked, remaining, steps):
        nonlocal states
        if states >= limit:
            raise SearchLimit
        states += 1
        if (all(not rows[j][1] for j in group)
                or all(any(need <= asked for need in certificates[j]) for j in group)):
            return len(group), 0, None
        best, total, chosen = 0, 0, None
        if steps:
            for key in choices:
                price = costs[key]
                if key in asked or price > remaining:
                    continue
                branches = defaultdict(list)
                for j in group:
                    branches[columns[key][j]].append(j)
                settled, spent = 0, price * len(group)
                for branch in branches.values():
                    done, extra, _ = solve(tuple(branch), asked.union((key,)),
                                           remaining-price, steps-1)
                    settled += done
                    spent += extra
                if (settled, -spent) > (best, -total):
                    best, total, chosen = settled, spent, key
        return best, total, chosen

    try:
        settled, total, chosen = solve(tuple(range(len(rows))), frozenset(), budget, rounds)
        return BudgetQuestion(chosen, settled, total, states)
    except (SearchLimit, RecursionError):
        return BudgetQuestion(None, None, None, states)
    finally:
        solve.cache_clear()
