"""Exact state merging for a finite table when few states must be removed."""

from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations

from .reprojection import Question
from ..theory import Principle


MERGING = Principle(
    "merge", "有限集合划分",
    "一组情形可直接回答的问题恰为该组内答案恒定的列。",
    "输入和问题均等权，只允许确定作答或要求补读。编码只依赖问题的答案组合。",
    "合并损失等于被合并的情形数乘以组内有分歧的问题数。",
    "若某组直接输出了有分歧的答案，或实测补问数与计算值不符，拒绝该编码。",
    "docs/research/experiments/TRANSFER.md")


@dataclass(frozen=True)
class Packing:
    groups: tuple[tuple[int, ...], ...]
    loss: int


def pack(book, capacity):
    """Minimize the number of ambiguous input-question pairs, not read cost.

    Indexes refer to book.signatures. Each input and target has unit weight.
    Complexity is combinatorial in the number of states to be merged.
    """
    if type(capacity) is not int or capacity < 1:
        raise ValueError("可保留的状态数须为正整数")
    n = book.states
    need = n - capacity
    weights = tuple(map(len, book.groups))
    singletons = tuple((i,) for i in range(n))
    if need <= 0:
        return Packing(singletons, 0)

    def loss(group):
        columns = zip(*(book.signatures[i] for i in group))
        return sum(weights[i] for i in group) * sum(len(set(col)) > 1 for col in columns)

    if capacity == 1:
        group = tuple(range(n))
        return Packing((group,), loss(group))

    # A feasible bound from greedy merging. No greedy step is mandatory.
    active = {group: 0 for group in singletons}
    while len(active) > capacity:
        _, a, b = min((loss(x+y)-active[x]-active[y], x, y) for x, y in combinations(active, 2))
        del active[a], active[b]
        active[a+b] = loss(a+b)
    best = Packing(tuple(sorted(active)), sum(active.values()))

    # A group of size k replaces k singletons, saving k-1 slots. The
    # non-singleton groups form a disjoint packing saving exactly 'need'.
    options = []
    for k in range(2, need+2):
        for group in combinations(range(n), k):
            cost = loss(group)
            if cost < best.loss:
                mask = sum(1 << i for i in group)
                options.append((Fraction(cost, k-1), cost, k-1, mask, group))
    options.sort()

    def search(start, remaining, used, cost, selected):
        nonlocal best
        if remaining == 0:
            if cost < best.loss:
                rest = tuple(g for g in singletons if not used & (1 << g[0]))
                best = Packing(tuple(sorted(selected + rest)), cost)
            return
        for i in range(start, len(options)):
            rate, price, saving, mask, group = options[i]
            # Later groups cannot have lower cost per slot. This lower
            # bound ignores overlap, so it can only underestimate the cost.
            if cost + remaining * rate >= best.loss:
                break
            if saving <= remaining and not used & mask:
                search(i+1, remaining-saving, used | mask, cost+price, selected+(group,))

    search(0, need, 0, 0, ())
    return best


def packed_question(engine, targets, capacity):
    """Derive a new code only from approved answers, never from record IDs."""
    book = engine.partition(targets)
    result = pack(book, capacity)
    width = len(str(len(result.groups)-1))
    codes = {book.signatures[i]: str(code).zfill(width)
             for code, group in enumerate(result.groups) for i in group}
    terms = tuple(engine.questions[k] for k in book.goals)

    def evaluate(facts):
        return codes[tuple(q.evaluate(facts) for q in terms)]

    return Question(f"最多保留 {capacity} 种状态", MERGING, evaluate), result
