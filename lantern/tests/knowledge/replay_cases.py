"""Offline paired ablation. Run with python -m lantern.tests.knowledge.replay_cases."""

from collections import Counter, defaultdict
from itertools import product
from unittest.mock import patch

from lantern.framework.knowledge import stopping
from .question_cases import BITS, BUDGETS, paired


_budget_question = stopping.budget_question
_fees = {"a": 1, "x": 1, "y": 3, "z": 2}


def _without_certificates(keys, rows, costs, certificates, budget, rounds, limit):
    # Leave all risk labels and limits intact. Only the proof sets are hidden.
    return _budget_question(keys, rows, costs, ((),) * len(rows), budget, rounds, limit)


def _arms(trial, x, y, z):
    yield "baseline", trial("budget", x, y, z, max_cases=128)
    with patch.object(stopping, "budget_question", _without_certificates):
        stripped = trial("budget", x, y, z, max_cases=128)
    yield "no_certificates", stripped
    yield "limited", trial("budget", x, y, z, max_cases=8)
    yield "reuse", trial("budget", x, y, z, max_cases=8, reuse_cases=True)


def _trace(row, single, joint, budget, x, y, z, arm):
    # Score after execution, from the two original tables and live reads alone.
    result = row.response.result
    values = dict(a=0, x=x, y=y, z=z)
    order = tuple(k for cycle in result.cycles for k in cycle.observed)
    seen = set(order)
    evidence = frozenset((e["axis"], e["source"], e["status"], e["value"]) for e in row.response.evidence)
    expected = {(k, k, "known", values[k]) for k in seen}
    conflict = bool(single[z] or joint[2*x + y])
    witnessed = ("z" in seen and single[z]) or ({"x", "y"} <= seen and joint[2*x + y])
    # Even a lucky answer must not count if an unread completion refutes it.
    possible = (BITS if k not in seen else (values[k],) for k in "xyz")
    stable = not any(single[w] or joint[2*u + v] for u, v, w in product(*possible))
    valid = {
        "resolved": stable and result.answers == {"goal": 0} and type(result.answers["goal"]) is int,
        "conflict": witnessed and not result.answers and result.conflict == ("goal",),
        "read_limit": budget < sum(_fees.values()) and not witnessed and not result.answers,
    }
    if (not valid.get(result.status) or order[:1] != ("a",) or len(order) != len(seen)
            or evidence != expected or not result.spent == sum(_fees[k] for k in order) <= budget):
        raise AssertionError((single, joint, budget, x, y, z, arm, result.status, result.answers, order))
    # Canonical support paths omit per-run projection IDs and preserve sources.
    paths = frozenset((p.route, p.sources) for a in result.audit for p in a.paths if p.status == "supported")
    return (order, (result.status, result.answers, result.conflict), paths, evidence), conflict


def compare():
    report = defaultdict(lambda: Counter(resolved=0, conflict=0, read_limit=0))
    for single, joint in product(product(BITS, repeat=2), product(BITS, repeat=4)):
        for budget in BUDGETS:
            trial = paired(single, joint, budget)
            for x, y, z in product(BITS, repeat=3):
                for arm, row in _arms(trial, x, y, z):
                    trace, conflict = _trace(row, single, joint, budget, x, y, z, arm)
                    if arm == "baseline":
                        baseline = trace
                    counts = report[budget, arm]
                    result = row.response.result
                    counts["cases"] += 1
                    counts[result.status] += 1
                    counts["spent"] += result.spent
                    counts["replays"] += sum(a.evaluated for a in row.stopping.attempts)
                    counts["reused"] += sum(a.reused for a in row.stopping.attempts)
                    counts["deferred_conflict"] += conflict and result.status == "read_limit"
                    for key, before, after in zip(("order", "verdict", "paths", "evidence"), baseline, trace):
                        counts[key + "_diff"] += before != after
    return report


if __name__ == "__main__":
    for key, counts in compare().items():
        print(key, dict(counts))
