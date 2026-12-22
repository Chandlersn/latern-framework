"""Solve a licensed comparison for one variable, then validate its three outcomes."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction

from ..theory import Hypothesis, Moment, Principle, hypotheses


THRESHOLD = Principle(
    "threshold", "正比例关系与临界值",
    "把同尺度比较中的一侧写成正系数乘以可变读数。用另一侧的量除以系数，得到两侧相等时的临界读数。",
    "可变读数只出现一次，余下因子固定且为正。刻度和装置条件沿用原比较的前提。",
    "低于、等于、高于临界值三种关系应各自对应稳定的结果，换用留出的读数仍应成立。",
    "若同一关系出现不同结果，或验证时出现反例，撤回精确预测资格。",
    "https://openstax.org/books/university-physics-volume-1/pages/12-1-conditions-for-static-equilibrium")


def _factors(term):
    return (term.load, term.arm) if isinstance(term, Moment) else (term,)


def _positive(value):
    if type(value) is not int or value < 1:
        raise ValueError("该实验使用正整数刻度")
    return value


@dataclass(frozen=True)
class Boundary:
    origin: Hypothesis
    variable: str
    fixed: tuple[str, ...]
    divisor: str | None

    @property
    def expression(self):
        lhs = " × ".join(self.fixed)
        return f"（{lhs}）÷ {self.divisor}" if self.divisor else lhs

    def value(self, facts):
        numerator = 1
        for key in self.fixed:
            numerator *= _positive(facts[key])
        denom = _positive(facts[self.divisor]) if self.divisor else 1
        return Fraction(numerator, denom)

    def side(self, facts, setting):
        difference = _positive(setting) - self.value(facts)
        return (difference > 0) - (difference < 0)


def derive(schema, variable):
    """The formula search cannot inspect training or evaluation labels."""
    if variable not in schema:
        raise ValueError("未登记要改变的量")
    for h in hypotheses(schema):
        if h.op != "order":
            continue
        left, right = _factors(h.left), _factors(h.right)
        if (left + right).count(variable) != 1:
            continue
        fixed, varying = (left, right) if variable in right else (right, left)
        rest = tuple(k for k in varying if k != variable)
        yield Boundary(h, variable, fixed, rest[0] if rest else None)


@dataclass(frozen=True)
class Trial:
    boundary: Boundary
    labels: tuple[str | None, ...]  # below, equal, above
    support: tuple[int, ...]
    training: tuple[int, int]
    validation: tuple[int, int]

    @property
    def accepted(self):
        return (min(self.support) > 0 and self.training[0] == self.training[1]
                and self.validation[0] == self.validation[1])

    def predict(self, facts, setting):
        if not self.accepted:
            raise ValueError("候选尚未通过精确预测检验")
        return self.labels[self.boundary.side(facts, setting) + 1]


def validate_boundaries(train, dev, schema, variable):
    candidates = tuple(derive(schema, variable))
    train, dev = tuple(train), tuple(dev)
    ids = {r.uid for r in train + dev}
    if not train or not dev or len(ids) != len(train) + len(dev):
        raise ValueError("训练、验证应非空且编号互不重叠")
    trials = []
    for rule in candidates:
        votes = defaultdict(Counter)
        for row in train:
            votes[rule.side(row.fields, row.fields[variable])][row.label] += 1
        mapping = {side: min(counts, key=lambda k: (-counts[k], k))
                   for side, counts in votes.items()}
        train_ok = sum(max(counts.values()) for counts in votes.values())
        dev_ok = sum(mapping.get(rule.side(row.fields, row.fields[variable])) == row.label
                     for row in dev)
        trials.append(Trial(rule, tuple(mapping.get(k) for k in (-1, 0, 1)),
                            tuple(sum(votes[k].values()) for k in (-1, 0, 1)),
                            (train_ok, len(train)), (dev_ok, len(dev))))
    return tuple(trials)
