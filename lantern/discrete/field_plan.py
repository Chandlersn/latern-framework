"""Plan raw reads for a frozen classifier on a declared finite integer grid."""

from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations, product
from types import MappingProxyType

from ..core import Axis, Case, Space


@dataclass(frozen=True)
class Reading:
    status: str
    conclusion: str | None
    trace: tuple[tuple[str, int | None], ...]


@dataclass(frozen=True)
class Outcome:
    label: str
    count: int
    example: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class Audit:
    status: str
    outcomes: tuple[Outcome, ...] = ()
    minimum_sets: tuple[tuple[str, ...], ...] = ()

    @property
    def conclusion(self):
        return self.outcomes[0].label if len(self.outcomes) == 1 else None


class FieldPlan:
    """All input tuples have equal weight. Only certify unanimous model outputs.

    The declared domains must hold for unread values too. No real labels
    or test frequencies are accepted. Enumerating a large grid is expensive.
    """

    def __init__(self, model, domains):
        values = {key: tuple(domain) for key, domain in domains.items()}
        needed = {k for rule in model.projections for k in rule.inputs}
        if not values or not needed.issubset(values):
            raise ValueError("需要为所有原始读数声明有限取值")
        for domain in values.values():
            if (not domain or any(type(v) is not int for v in domain)
                    or len(set(domain)) != len(domain)):
                raise ValueError("每个取值范围需要不重复的整数")
        points = []
        for point in product(*values.values()):
            fields = dict(zip(values, point))
            pred = model.predict(fields)
            if pred.majority is None or any(v is None for _, v in pred.trace):
                raise ValueError("模型在声明范围内有无法判断或无效的输入")
            points.append((point, pred.majority))
        self._build(values, points)

    @classmethod
    def _conditional(cls, domains, predictions):
        """Restrict a declared grid to the completions of an earlier summary."""
        plan = cls.__new__(cls)
        plan._build(dict(domains), tuple(predictions))
        return plan

    def _build(self, values, points):
        self.domains = MappingProxyType(values)
        self.size = len(points)
        axes = [Axis(key, f"读取{key}") for key in values]
        rows = [Case(dict(zip(values, map(str, point))), label) for point, label in points]
        self.space = Space(axes, rows)
        self._points = tuple(points)
        self._lookup = lru_cache(maxsize=8192)(self._outcomes)

    def _validate(self, known):
        for key, v in known.items():
            if key not in self.domains:
                raise KeyError(key)
            if v is None:
                return "unknown"
            if type(v) is not int or v not in self.domains[key]:
                return "outside"

    def _outcomes(self, evidence):
        counts, examples = {}, {}
        for point, label in self._points:
            if all(point[i] == v for i, v in evidence):
                counts[label] = counts.get(label, 0) + 1
                examples.setdefault(label, point)
        return tuple(Outcome(k, counts[k], tuple(zip(self.domains, examples[k]))) for k in counts)

    def audit(self, known, *, minimize=False):
        """Show one completion per possible outcome, conditional on this grid.

        The optional shortest sufficient subsets are retrospective. They do
        not tell a reader which unknown values to acquire in advance.
        """
        invalid = self._validate(known)
        if invalid:
            return Audit(invalid)
        keys = tuple(self.domains)
        evidence = tuple((i, known[k]) for i, k in enumerate(keys) if k in known)
        answers = self._lookup(evidence)
        if not answers:
            return Audit("conflict")
        if len(answers) != 1:
            return Audit("unresolved", answers)
        smallest = ()
        if minimize:
            for size in range(len(evidence) + 1):
                smallest = tuple(tuple(keys[i] for i, _ in subset)
                                 for subset in combinations(evidence, size)
                                 if len(self._lookup(subset)) == 1)
                if smallest:
                    break
        return Audit("resolved", answers, smallest)

    def read(self, get, *, budget=None, known=None):
        """Budget and trace count only new reads. Recheck prior facts on this grid."""
        if budget is None:
            budget = len(self.domains)
        if type(budget) is not int or budget < 0:
            raise ValueError("读取预算应为非负整数")
        known = {} if known is None else dict(known)
        invalid = self._validate(known)
        if invalid:
            return Reading(invalid, None, ())
        trace, seen = [], {key: str(v) for key, v in known.items()}
        while True:
            step = self.space.decide(seen, budget - len(trace))
            if step.next_axis is None:
                # All values in seen have already passed the domain check.
                # An impossible value here contradicts the earlier summary.
                status = "conflict" if step.status == "outside" else step.status
                return Reading(status, step.conclusion, tuple(trace))
            key = step.next_axis.key
            value = get(key)
            if type(value) is not int or value not in self.domains[key]:
                trace.append((key, None))
                return Reading("unknown" if value is None else "outside", None, tuple(trace))
            trace.append((key, value))
            seen[key] = str(value)
