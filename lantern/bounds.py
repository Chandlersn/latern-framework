"""Bounds from ordered examples. No numeric prediction formula is fitted."""

from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class Bounds:
    possible: tuple[str, ...]
    lower_witness: str | None
    upper_witness: str | None

    @property
    def conclusion(self):
        return self.possible[0] if len(self.possible) == 1 else None


class Monotone:
    """Each increasing coordinate can only raise the label, each decreasing one lower it."""

    def __init__(self, records, *, increasing, decreasing, labels, basis):
        self.increasing = tuple(increasing)
        self.decreasing = tuple(decreasing)
        self.labels = tuple(labels)
        self.basis = basis
        keys = self.increasing + self.decreasing
        if not keys or len(set(keys)) != len(keys) or len(set(self.labels)) != len(self.labels):
            raise ValueError("需要互不重复的观测和有序结果")
        if len(self.labels) < 2 or not basis or not basis.source:
            raise ValueError("需要结果顺序及单调性依据")
        self.rows = tuple((self._key(r.fields), self.labels.index(r.label), r.uid) for r in records)
        # Two conflicting labelled examples invalidate the assumed partial order.
        for point, value, uid in self.rows:
            for other, level, ref in self.rows:
                if level > value and self._below(other, point):
                    raise ValueError(f"样本 {ref} 和 {uid} 与单调性前提冲突")

    def _key(self, fields):
        if any(type(fields[k]) not in (int, float) or not isfinite(fields[k])
               for k in self.increasing + self.decreasing):
            raise ValueError("单调性检验需要完整的有限数值")
        return (tuple(fields[k] for k in self.increasing)
                + tuple(-fields[k] for k in self.decreasing))

    @staticmethod
    def _below(a, b):
        return all(x <= y for x, y in zip(a, b))

    def bound(self, fields):
        point = self._key(fields)
        lo, hi = 0, len(self.labels)-1
        lower = upper = None
        for example, value, uid in self.rows:
            if value > lo and self._below(example, point):
                lo, lower = value, uid
            if value < hi and self._below(point, example):
                hi, upper = value, uid
        return Bounds(self.labels[lo:hi+1], lower, upper)
