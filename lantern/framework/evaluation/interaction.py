"""Re-examine numerical measurements on a fixed path, without requesting any evidence."""

from collections import defaultdict
from dataclasses import dataclass, field
from fractions import Fraction
from hashlib import sha256
from itertools import combinations, product
from math import isfinite
from typing import Mapping, NamedTuple

from ...discovery import Projection
from ...theory import Principle
from ..contracts import Exportable, PartitionIdentity, frozen, names, partition_independence
from .relations import HIGHER, OrderCheck, RelationAxis, contrast, direction_margin, signs


INTERACTION = Principle(
    "interaction", "统计学中的二因素交互作用",
    "一个已读量与误判频率的关联可能随另一已读量的区间变化。",
    "同一任务与测量范围，两个投影的原始输入不重叠。每个交叉格均需有拟合和验证记录。",
    "相同切分下允许交互，可能比只叠加两项作用更准确地估计原判断出错的可能。",
    "若验证时方向改变、支持不足或误差未严格下降，搁置这项交互。仍需独立材料检验。",
    "https://www.itl.nist.gov/div898/handbook/pri/section2/pri212.htm")


@dataclass(frozen=True)
class Recut(Exportable):
    question: int  # One-based index in the original path, with the review appended if present.
    projection: Projection
    threshold: int | float


@dataclass(frozen=True)
class RiskTable(Exportable):
    cuts: tuple[Recut, ...]
    fit_counts: tuple[int, ...]
    fit_errors: tuple[int, ...]
    validation_counts: tuple[int, ...]
    validation_errors: tuple[int, ...]
    probabilities: tuple[float, ...]
    validation_loss: float
    fit_partition: PartitionIdentity | None = field(default=None, metadata={"optional": True})
    validation_partition: PartitionIdentity | None = field(default=None, metadata={"optional": True})
    test_partition: PartitionIdentity | None = field(default=None, metadata={"optional": True})
    fit_sample_ids: tuple[str, ...] | None = field(default=None, repr=False, metadata={"private": True})
    validation_sample_ids: tuple[str, ...] | None = field(default=None, repr=False, metadata={"private": True})

    def __post_init__(self):
        if not isinstance(self.cuts, tuple):
            raise ValueError("cuts must be a tuple")
        numbers = tuple(cut.question for cut in self.cuts)
        if len(set(numbers)) != len(numbers):
            raise ValueError("cut question numbers must be distinct")
        cells = 1 << len(self.cuts)
        for label, partition in (
            ("fit_partition", self.fit_partition),
            ("validation_partition", self.validation_partition),
            ("test_partition", self.test_partition),
        ):
            if partition is not None and not isinstance(partition, PartitionIdentity):
                raise TypeError(f"{label} must be a PartitionIdentity or None")
        for label, values in (
            ("fit_counts", self.fit_counts), ("fit_errors", self.fit_errors),
            ("validation_counts", self.validation_counts),
            ("validation_errors", self.validation_errors),
        ):
            if not isinstance(values, tuple) or len(values) != cells:
                raise ValueError(f"{label} must be a tuple of {cells} cells")
        for counts, errors, label in (
            (self.fit_counts, self.fit_errors, "fit"),
            (self.validation_counts, self.validation_errors, "validation"),
        ):
            for count, error in zip(counts, errors):
                if type(count) is not int or count < 1:
                    raise ValueError(f"{label} support must be a positive integer")
                if type(error) is not int or not 0 <= error <= count:
                    raise ValueError(f"{label} errors must be within support")
        if not isinstance(self.probabilities, tuple) or (
                self.probabilities and len(self.probabilities) != cells):
            raise ValueError("probabilities must be empty or match the cell count")
        if any(not isfinite(p) for p in self.probabilities):
            raise ValueError("probabilities must be finite")
        if not isfinite(self.validation_loss):
            raise ValueError("validation loss must be finite")
        for role, counts in (("fit", self.fit_counts), ("validation", self.validation_counts)):
            key = role + "_sample_ids"
            ids = getattr(self, key)
            if ids is not None:
                if not isinstance(ids, (tuple, list)) or len(ids) != sum(counts):
                    raise ValueError(f"{key} must identify every sample once")
                object.__setattr__(self, key, tuple(sorted(names(ids))))

    def validation_evidence(self, other):
        """Compare the actual fit side to the actual validation side."""
        kind, source = partition_independence(self.fit_partition, other.validation_partition)
        left, right = self.fit_sample_ids, other.validation_sample_ids
        if left is None and right is None:
            return kind, source, "unknown" if kind == "unknown" else "declared_sources"
        if left is None or right is None:
            return "unknown", source, "incomplete_sample_ids"
        if not set(left).isdisjoint(right):
            return "overlap", source, "overlapping_sample_ids"
        return kind, source, "disjoint_sample_ids"

    def validation_independence(self):
        """Return (status, source) for fit vs validation partition identity."""
        return self.validation_evidence(self)[:2]

    def relation(self, sample="fit"):
        """Project empirical cell rates, independently of the fitted probabilities."""
        return RelationAxis.from_table(self, sample)

    def reduce_conditions(self, *, projected=(), objective="sign", min_support=4,
                          search_limit=10000, validation=None):
        """Find fixed and adaptive condition sets without requesting new evidence."""
        from .conditions import reduce_conditions
        return reduce_conditions(self, validation, projected=projected,
                                 objective=objective, min_support=min_support,
                                 search_limit=search_limit)


@dataclass(frozen=True)
class InteractionReport(Exportable):
    status: str
    phase: str | None = None
    selected: str | None = None
    control: str | None = None
    scores: Mapping[str, float] = field(default_factory=lambda: frozen({}))
    tables: Mapping[str, RiskTable] = field(default_factory=lambda: frozen({}))
    cells: Mapping[str, int] = field(default_factory=lambda: frozen({}))
    candidates: int = 0
    spent: int = 0
    basis: Principle = INTERACTION
    base: str | None = field(default=None, metadata={"optional": True})
    levels: tuple[OrderCheck, ...] = field(default=(), metadata={"optional": True})

    @property
    def risk(self):
        return self.scores.get(self.selected)


class _Path(NamedTuple):
    trigger: object
    vote: str
    phase: str
    scope: str | None
    answers: tuple


@dataclass(frozen=True)
class _View:
    key: _Path
    terms: tuple
    values: tuple = field(repr=False)


def snapshot(pending, reviewed, check, archive, scope):
    """No reader, facts, target label or unrelated cached fields are available to the fit."""
    if pending is None:
        return None, "not_applicable"
    _, report = pending
    if report.status != "reference_agreement" and (
            scope != "auto" or 2*max(report.votes.values()) <= sum(report.votes.values())):
        return None, "not_applicable"
    steps = report.steps
    if reviewed:
        if check is None or check.warning is None:
            return None, "incomplete_review"
        if check.warning:
            return None, "already_flagged"
        steps += (check.step,)
    phase = "after" if reviewed else "before"
    key = _Path(report.trigger, report.majority, phase, check.scope if reviewed else None,
                tuple((s.projection, s.response) for s in steps))
    terms, values = [], [None]*len(steps)
    for i, step in enumerate(steps):
        if step.response is None:
            continue
        p = step.projection
        if any(k not in archive or archive[k].status != "known" for k in p.inputs):
            return None, "missing_reading"
        value = p.measure({k: archive[k].value for k in p.inputs})
        if type(value) in (int, float):
            terms.append((i+1, p, step.basis.scope))
            values[i] = value
    return _View(key, tuple(terms), tuple(values)), None


def _cell(cuts, values):
    index = 0
    for cut in cuts:
        index = 2*index + int(values[cut.question-1] > cut.threshold)
    return index


def _counts(cuts, rows):
    counts = [0]*(1 << len(cuts))
    errors = counts.copy()
    for values, error in rows:
        i = _cell(cuts, values)
        counts[i] += 1
        errors[i] += error
    return tuple(counts), tuple(errors)


def _rates(counts, errors):
    return tuple(Fraction(e, n) for n, e in zip(counts, errors))


def _loss(counts, errors, rates):
    return sum(e*(1-p)**2 + (n-e)*p**2
               for n, e, p in zip(counts, errors, rates)) / sum(counts)


def _difference(rates):
    return contrast(rates)


def _additive(counts, rates):
    """Two axes without their interaction. Higher orders use the same constraint."""
    return _without_highest(counts, rates)


def _without_highest(counts, rates):
    """Bounded weighted least squares with only the full contrast constrained to zero."""
    coefficients = signs(len(counts))
    free, result = set(range(len(counts))), list(rates)
    while free:
        # Project onto the zero-contrast plane. Fix saturated cells at the
        # boundary and solve again for the remaining cells.
        shift = _difference(result) / sum(Fraction(1, counts[i]) for i in free)
        proposed = {i: rates[i] - coefficients[i]*shift/counts[i] for i in free}
        saturated = {i for i, x in proposed.items() if x < 0 or x > 1}
        if not saturated:
            for i, x in proposed.items():
                result[i] = x
            break
        for i in saturated:
            result[i] = Fraction(int(proposed[i] > 1))
        free -= saturated
    return tuple(result)


def _candidates(terms, train, orders=(1, 2)):
    groups = []
    for number, projection, scope in terms:
        values = sorted(v[number-1] for v, _ in train)
        points = sorted({values[(k*len(values)-1)//4] for k in (1, 2, 3)})
        cuts = tuple(Recut(number, projection, x) for x in points if x < values[-1])
        if cuts:
            groups.append((scope, set(projection.inputs), cuts))
    # Canonical subsets only. Do not require a prefix to pass a predictive test.
    for order in orders:
        for subset in combinations(groups, order):
            if len({scope for scope, _, _ in subset}) != 1:
                continue
            fields = [k for _, inputs, _ in subset for k in inputs]
            if len(set(fields)) == len(fields):
                yield from product(*(cuts for _, _, cuts in subset))


@dataclass(frozen=True)
class _Model:
    status: str
    selected: str | None
    control: str | None
    tables: Mapping[str, RiskTable]
    candidates: int
    base: str | None = None
    levels: tuple[OrderCheck, ...] = ()

    def predict(self, view):
        cells = {key: _cell(t.cuts, view.values) for key, t in self.tables.items()}
        scores = {key: t.probabilities[cells[key]] for key, t in self.tables.items()}
        return InteractionReport(self.status, view.key.phase, self.selected, self.control,
                                 frozen(scores), self.tables, frozen(cells), self.candidates,
                                 basis=HIGHER if self.levels else INTERACTION,
                                 base=self.base, levels=self.levels)


def _fit_base(terms, train, validation, support, search_limit):
    if min(len(train), len(validation)) < support:
        return _Model("insufficient_support", None, None, frozen({}), 0)
    best = {}

    def record(key, cuts, counts, errors, rates):
        loss = _loss(counts, errors, rates)
        if key not in best or loss < best[key][0]:
            best[key] = loss, cuts, counts, errors, rates

    totals = _counts((), train)
    record("path", (), *totals, _rates(*totals))
    tried, limited = 0, False
    for cuts in _candidates(terms, train):
        if tried >= search_limit:
            limited = True
            break
        tried += 1
        counts, errors = _counts(cuts, train)
        if min(counts) < support:
            continue
        rates = _rates(counts, errors)
        if len(cuts) == 1:
            record("single", cuts, counts, errors, rates)
        else:
            record("additive", cuts, counts, errors, _additive(counts, rates))
            record("joint", cuts, counts, errors, rates)
    if limited:
        best = {"path": best["path"]}
    elif "joint" in best:
        _, cuts, counts, errors, rates = best["joint"]
        record("matched", cuts, counts, errors, _additive(counts, rates))

    # The validation rows cannot change a threshold or nominate a runner-up.
    tables, losses, consistent = {}, {}, False
    for key, (_, cuts, counts, errors, rates) in best.items():
        sizes, wrong = _counts(cuts, validation)
        if min(sizes) < support:
            continue
        losses[key] = _loss(sizes, wrong, rates)
        tables[key] = RiskTable(cuts, counts, errors, sizes, wrong,
                                tuple(map(float, rates)), float(losses[key]))
        if key == "joint":
            consistent = _difference(rates)*_difference(_rates(sizes, wrong)) > 0
    control = min((k for k in ("path", "single", "additive") if k in losses), key=losses.get)
    selected = control
    if limited:
        status = "search_limit"
    elif "joint" not in best:
        status = "no_pair"
    elif "joint" not in tables:
        status = "sparse_validation"
    elif not consistent:
        status = "inconsistent"
    elif losses["joint"] >= min(losses[control], losses["matched"]):
        status = "no_gain"
    else:
        selected, status = "joint", "validated"
    return _Model(status, selected, control, frozen(tables), tried)


def _advantage(candidate, controls, validation):
    """Worst validation advantage after any single deletion. Predictions stay frozen."""
    if len(validation) < 2:
        return None

    def error(model, values, y):
        cuts, rates = model
        return (rates[_cell(cuts, values)] - y)**2

    totals = [Fraction(0)]*len(controls)
    largest = [Fraction(-1)]*len(controls)
    for values, y in validation:
        loss = error(candidate, values, y)
        for i, control in enumerate(controls):
            diff = error(control, values, y) - loss
            totals[i] += diff
            largest[i] = max(largest[i], diff)
    return min(t-m for t, m in zip(totals, largest))/(len(validation)-1)


def _level(order, terms, train, validation, support, remaining, prior, tables):
    tried, best = 0, {}
    full, lower, matched = (f"{kind}_{order}" for kind in ("order", "lower", "matched"))
    for cuts in _candidates(terms, train, (order,)):
        if tried >= remaining:
            return OrderCheck(order, "search_limit", tried)
        tried += 1
        counts, errors = _counts(cuts, train)
        if min(counts) < support:
            continue
        rates = _rates(counts, errors)
        for key, p in ((full, rates), (lower, _without_highest(counts, rates))):
            loss = _loss(counts, errors, p)
            if key not in best or loss < best[key][0]:
                best[key] = loss, cuts, counts, errors, p
    if not best:
        return OrderCheck(order, "no_grid", tried)

    _, cuts, counts, errors, rates = best[full]
    best[matched] = None, cuts, counts, errors, _without_highest(counts, rates)
    losses, predictions = {}, {}
    for key, (_, rules, n, e, p) in best.items():
        sizes, wrong = _counts(rules, validation)
        if min(sizes) < support:
            continue
        losses[key] = _loss(sizes, wrong, p)
        predictions[key] = rules, p
        tables[key] = RiskTable(rules, n, e, sizes, wrong, tuple(map(float, p)), float(losses[key]))
    if full not in losses:
        return OrderCheck(order, "sparse_validation", tried)
    if lower not in losses:
        return OrderCheck(order, "sparse_control", tried)

    previous = tables[prior]
    p = _rates(previous.fit_counts, previous.fit_errors)
    if prior == "additive":
        p = _without_highest(previous.fit_counts, p)
    previous_loss = _loss(previous.validation_counts, previous.validation_errors, p)
    current = tables[full]
    sizes, wrong = current.validation_counts, current.validation_errors
    delta = contrast(rates)
    observed = contrast(_rates(sizes, wrong))
    margins = (direction_margin(counts, errors), direction_margin(sizes, wrong))
    direction = min(margins) if None not in margins else None
    advantage = None
    if delta*observed <= 0:
        status = "inconsistent"
    elif losses[full] >= min(previous_loss, losses[lower], losses[matched]):
        status = "no_gain"
    elif direction is None or direction <= 0:
        status = "fragile_direction"
    else:
        controls = ((previous.cuts, p), predictions[lower], predictions[matched])
        advantage = _advantage(predictions[full], controls, validation)
        status = "validated" if advantage is not None and advantage > 0 else "fragile_gain"
    return OrderCheck(order, status, tried, float(delta), float(observed),
                      float(direction) if direction is not None else None,
                      float(advantage) if advantage is not None else None)


def _fit(terms, train, validation, support, search_limit, max_order=2):
    base = _fit_base(terms, train, validation, support, search_limit)
    if max_order == 2 or base.selected is None or base.status == "search_limit":
        return base
    selected, tables, tried, checks = base.selected, dict(base.tables), base.candidates, []
    for order in range(3, min(len(terms), max_order)+1):
        # Check support before allocating a 2**order table. Higher orders cannot fit either.
        if min(len(train), len(validation)) < support << order:
            checks.append(OrderCheck(order, "insufficient_cells", 0))
            break
        check = _level(order, terms, train, validation, support, search_limit-tried, selected, tables)
        checks.append(check)
        tried += check.candidates
        if check.status == "search_limit":
            break
        if check.status == "validated":
            selected = f"order_{order}"
    status = "recursive" if selected != base.selected else base.status
    return _Model(status, selected, base.control, frozen(tables), tried, base.selected, tuple(checks))


def partition(uid):
    return sha256(("lantern-interaction-v1/" + uid).encode()).digest()[0] % 2


class InteractionFit:
    """Transient calibration data. Only aggregate tables and fitted cuts survive fit."""

    def __init__(self):
        self.groups = defaultdict(lambda: ([], []))
        self.terms = {}

    def observe(self, session, app, reference, scope, row):
        _, view, status = session._projection_view(app, reference, scope)
        if status is None:
            self.terms[view.key] = view.terms
            self.groups[view.key][partition(row.uid)].append((view.values, view.key.vote != row.label))

    def finish(self, support, search_limit, max_order=2):
        return frozen({key: _fit(self.terms[key], train, validation, support, search_limit, max_order)
                       for key, (train, validation) in self.groups.items()})
