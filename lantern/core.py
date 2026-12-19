"""Plan discrete observations under a cost budget. Python 3.10+, stdlib only."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from types import MappingProxyType
from typing import Mapping


@dataclass(frozen=True)
class Axis:
    key: str
    question: str
    cost: int = 1
    fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class Case:
    """A complete reference case or a hypothetical world, never the test input."""

    values: Mapping[str, str]
    label: str
    weight: int = 1


@dataclass(frozen=True)
class Decision:
    status: str
    next_axis: Axis | None
    votes: dict[str, int]
    risk_now: float | None
    risk_after: float | None
    expected_cost: float

    @property
    def conclusion(self):
        # Report only unanimity within the supplied space. Never break ties here.
        return next(iter(self.votes)) if len(self.votes) == 1 else None


@dataclass(frozen=True)
class Collision:
    """Rows indistinguishable even after all available projections."""

    row_ids: tuple[int, ...]
    votes: dict[str, int]

    @property
    def minimum_errors(self):
        return sum(self.votes.values()) - max(self.votes.values())


def _positive(n):
    return type(n) is int and n > 0


def _text(s):
    return isinstance(s, str) and bool(s.strip())


class Space:
    """A joint table keeps dependencies between axes, including duplicates."""

    def __init__(self, axes, cases):
        axes = tuple(axes)
        if not axes or any(not (_text(a.key) and _text(a.question) and _positive(a.cost))
                           for a in axes):
            raise ValueError("每个维度需要名字、问题和正整数成本")
        self.axes = MappingProxyType({a.key: a for a in axes})
        if len(self.axes) != len(axes):
            raise ValueError("维度名字不能重复")
        if any(not isinstance(a.fields, tuple) or not all(map(_text, a.fields)) for a in axes):
            raise ValueError("原始字段应为名字组成的元组")
        self._fields = {a.key: frozenset(a.fields or (a.key,)) for a in axes}
        rows = []
        for c in cases:
            if (self.axes.keys() != c.values.keys() or not _text(c.label)
                    or not _positive(c.weight) or not all(map(_text, c.values.values()))):
                raise ValueError("参考情形必须覆盖全部维度，有明确标签和正整数权重")
            rows.append(Case(MappingProxyType(dict(c.values)), c.label, c.weight))
        if not rows:
            raise ValueError("至少需要一个参考情形")
        self._rows = tuple(rows)
        self.options = MappingProxyType({
            k: tuple(sorted({c.values[k] for c in rows})) for k in self.axes
        })
        self._solve = lru_cache(maxsize=16384)(self._search)

    def _votes(self, ids):
        v = Counter()
        for i in ids:
            c = self._rows[i]
            v[c.label] += c.weight
        return v

    def collisions(self):
        """Find the reference cases an axis designer should re-examine."""
        groups = defaultdict(list)
        for i, c in enumerate(self._rows):
            groups[tuple(c.values[k] for k in self.axes)].append(i)
        for ids in groups.values():
            votes = self._votes(ids)
            if len(votes) > 1:
                yield Collision(tuple(ids), dict(votes))

    def _allowed(self, available, budget, max_fields):
        # A field used by two tests is acquired only once on any branch.
        if max_fields is not None:
            used = set().union(*(self._fields[k] for k in self.axes if k not in available))
        for key in available:
            if self.axes[key].cost <= budget and (
                max_fields is None or len(used | self._fields[key]) <= max_fields
            ):
                yield key

    def _search(self, ids, available, budget, depth, max_fields):
        # Integers in units of reference weight. Tie-break by expected spend,
        # then by input order. Stopping is itself a candidate action.
        votes = self._votes(ids)
        mass = sum(votes.values())
        best = (mass - max(votes.values()), 0, None)
        if not best[0] or not depth or not budget:
            return best
        for key in self._allowed(available, budget, max_fields):
            cost = self.axes[key].cost
            groups = defaultdict(list)
            for i in ids:
                groups[self._rows[i].values[key]].append(i)
            if len(groups) < 2:
                continue
            remaining = tuple(k for k in available if k != key)
            wrong, spend = 0, cost * mass
            for group in groups.values():
                errors, price, _ = self._solve(tuple(group), remaining,
                                               budget - cost, depth - 1, max_fields)
                wrong += errors
                spend += price
            if (wrong, spend) < best[:2]:
                best = (wrong, spend, key)
        return best

    def decide(self, observations, remaining, *, horizon=None, max_fields=None, reserve=0):
        """Plan normally first. An explicit reserve permits extra fields at a blocked leaf."""
        if type(remaining) is not int or remaining < 0:
            raise ValueError("剩余预算应为非负整数")
        if horizon is not None and not _positive(horizon):
            raise ValueError("前瞻步数应为正整数")
        if max_fields is not None and (type(max_fields) is not int or max_fields < 0):
            raise ValueError("原始字段上限应为非负整数")
        if type(reserve) is not int or reserve < 0 or (reserve and max_fields is None):
            raise ValueError("备用字段数应为非负整数，使用时还需设置常规上限")
        for key, value in observations.items():
            if key not in self.axes:
                raise KeyError(key)
            if value is not None and value not in self.options[key]:
                return Decision("outside", None, {}, None, None, 0)
        ids = tuple(i for i, row in enumerate(self._rows)
                    if all(v is None or row.values[k] == v for k, v in observations.items()))
        if not ids:
            return Decision("conflict", None, {}, None, None, 0)
        keys = tuple(k for k in self.axes if k not in observations)
        v = self._votes(ids)
        weight = sum(v.values())
        depth = min(len(keys), remaining)
        if horizon is not None:
            depth = min(depth, horizon)
        errors, spend, key = self._solve(ids, keys, remaining, depth, max_fields)
        if reserve and key is None and errors and depth:
            used = set().union(*(self._fields[k] for k in observations))
            if len(used) >= max_fields:
                max_fields += reserve
                errors, spend, key = self._solve(ids, keys, remaining, depth, max_fields)
        if key is not None:
            status = "ask"
        elif len(v) == 1:
            status = "resolved"
        elif keys and not any(self._allowed(keys, remaining, max_fields)):
            status = "budget"
        else:
            status = "unresolved"
        return Decision(status, self.axes.get(key), dict(v),
                        (weight - max(v.values())) / weight, errors / weight, spend / weight)

    def run(self, observe, budget, *, horizon=None, max_fields=None, reserve=0):
        """Call observe(axis) only on selected axes. Unknown responses still cost."""
        answers = {}
        while True:
            plan = self.decide(answers, budget, horizon=horizon,
                               max_fields=max_fields, reserve=reserve)
            if plan.next_axis is None:
                return plan, answers
            a = plan.next_axis
            answers[a.key] = observe(a)
            budget -= a.cost
