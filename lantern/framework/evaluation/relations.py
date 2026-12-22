"""An ordered contrast remains a table over its unprojected conditions."""

from dataclasses import dataclass, field
from fractions import Fraction

from ...theory import Principle
from ..contracts import Exportable, PartitionIdentity


HIGHER = Principle(
    "higher_interaction", "统计学中的多因素交互作用",
    "在其余条件固定时，沿一个二值条件作差，结果仍可随其他条件而变。",
    "同一问答路径和测量范围，各项输入不重叠。每格都要有拟合和验证支持。",
    "高阶差值可能揭示只用低阶作用无法区分的原误判风险。",
    "若方向、留一稳定性或相对低阶模型的验证收益不足，保留原方案。",
    "https://www.itl.nist.gov/div898/handbook/pri/section3/pri3332.htm")


def _project(values, stride):
    """Subtract low from high, retaining the original order of all other bits."""
    return tuple(values[i+stride] - values[i] for i in range(len(values)) if not i & stride)


def contrast(values):
    """Collapse a complete binary table using one canonical order."""
    n = len(values)
    if not n or n & (n-1):
        raise ValueError("二分投影需要完整的格表")
    while len(values) > 1:
        values = _project(values, 1)
    return values[0]


def signs(size):
    order = size.bit_length()-1
    return tuple(-1 if (order-i.bit_count()) % 2 else 1 for i in range(size))


@dataclass(frozen=True)
class RelationAxis(Exportable):
    """Exact intermediate contrasts. Question numbers refer to the original trace."""
    cuts: tuple
    sample: str
    counts: tuple[int, ...]
    errors: tuple[int, ...]
    projected: tuple[int, ...]
    remaining: tuple[int, ...]
    _exact: tuple[Fraction, ...] = field(repr=False, metadata={"private": True})
    _parent: "RelationAxis | None" = field(default=None, repr=False, compare=False, metadata={"private": True})
    values: tuple[float, ...] = field(init=False)
    partition: PartitionIdentity | None = field(default=None, metadata={"optional": True})

    def __post_init__(self):
        object.__setattr__(self, "values", tuple(map(float, self._exact)))

    @classmethod
    def from_table(cls, table, sample):
        if sample not in ("fit", "validation"):
            raise ValueError("请选择 fit 或 validation 格表")
        counts = table.fit_counts if sample == "fit" else table.validation_counts
        errors = table.fit_errors if sample == "fit" else table.validation_errors
        numbers = tuple(c.question for c in table.cuts)
        if (len(set(numbers)) != len(numbers) or len(counts) != 1 << len(numbers)
                or len(errors) != len(counts) or any(n < 1 or not 0 <= e <= n for n, e in zip(counts, errors))):
            raise ValueError("关系轴需要可区分的题号和完整的非空格表")
        rates = tuple(Fraction(e, n) for n, e in zip(counts, errors))
        return cls(tuple(table.cuts), sample, tuple(counts), tuple(errors), (), numbers, rates,
                   partition=getattr(table, sample + "_partition", None))

    @property
    def inputs(self):
        return tuple(dict.fromkeys(k for c in self.cuts for k in c.projection.inputs))

    def trace(self):
        """Walk the recorded steps back to the empirical table. A difference has no unique inverse."""
        chain, step = [], self
        while step is not None:
            chain.append(step)
            step = step._parent
        return tuple(reversed(chain))

    def project(self, question):
        if type(question) is not int or question not in self.remaining:
            raise ValueError("该题不在剩余条件中")
        offset = self.remaining.index(question)
        stride = 1 << (len(self.remaining)-offset-1)
        rest = self.remaining[:offset] + self.remaining[offset+1:]
        return RelationAxis(self.cuts, self.sample, self.counts, self.errors, self.projected+(question,),
                            rest, _project(self._exact, stride), self, self.partition)


@dataclass(frozen=True)
class OrderCheck(Exportable):
    order: int
    status: str
    candidates: int
    fit_delta: float | None = None
    validation_delta: float | None = None
    min_direction: float | None = None
    min_advantage: float | None = None


def direction_margin(counts, errors):
    """Smallest signed contrast after deleting one row, with the cuts fixed."""
    if min(counts) < 2:
        return None
    delta = contrast(tuple(Fraction(e, n) for n, e in zip(counts, errors)))
    direction = 1 if delta >= 0 else -1
    worst = abs(delta)
    for n, e, sign in zip(counts, errors, signs(len(counts))):
        # Removing an error moves a rate down, removing a correct item moves it up.
        if sign == direction and e:
            worst = min(worst, abs(delta) - Fraction(n-e, n*(n-1)))
        if sign != direction and n > e:
            worst = min(worst, abs(delta) - Fraction(e, n*(n-1)))
    return worst
