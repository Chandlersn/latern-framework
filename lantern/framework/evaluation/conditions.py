"""Find the smallest set of conditions that preserves a projected relation."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from fractions import Fraction
from functools import lru_cache
from itertools import combinations, product
from math import ceil, isfinite

from ..contracts import Exportable, PartitionIdentity, fingerprint


def _condition_bit(value):
    if type(value) is not int or value not in (0, 1):
        raise ValueError("condition answers must be 0 or 1")
    return value


def _sign(value):
    return -1 if value < 0 else 1 if value > 0 else 0


def _label(key):
    if isinstance(key, tuple):
        return "(" + ",".join(_label(x) for x in key) + ")"
    return str(key)


@dataclass(frozen=True)
class ConditionOutcome(Exportable):
    """One cell of a relation after the projected conditions have been removed."""

    bits: tuple[int, ...]
    fit_value: float
    validation_value: float | None
    fit_sign: int
    validation_sign: int | None
    fit_support: int
    validation_support: int | None
    _fit_exact: object = field(repr=False, compare=False, metadata={"private": True})
    _validation_exact: object = field(repr=False, compare=False, metadata={"private": True})


@dataclass(frozen=True)
class ConditionGroup(Exportable):
    """Cells that a fixed condition subset treats as one outcome."""

    code: tuple[int, ...]
    label: str
    outcomes: tuple[int, ...]
    support: int


@dataclass(frozen=True)
class ConditionTree(Exportable):
    """An adaptive question tree over already recorded conditions."""

    condition: int | None
    outcomes: tuple[int, ...]
    label: str | None
    children: tuple[tuple[int, "ConditionTree"], ...] = ()
    query_cost: int = 0
    leaves: int = 1
    unresolved: bool = False

    def _child(self, bit):
        for branch, child in self.children:
            if bit == branch:
                return child
        raise ValueError("条件回答不在这棵树的分支中")

    def _follow(self, observed):
        if not isinstance(observed, Mapping):
            raise TypeError("observed 需要题号到 0 或 1 的映射")
        node = self
        while node.condition is not None and node.condition in observed:
            node = node._child(_condition_bit(observed[node.condition]))
        return node

    def next_condition(self, observed):
        """Return the next recorded condition required by this branch."""
        return self._follow(observed).condition

    def label_for(self, observed):
        """Return a settled label, or None while the branch still needs a condition."""
        node = self._follow(observed)
        return None if node.condition is not None or node.unresolved else node.label

    def evaluate(self, read):
        """Walk once using a callback that returns a bit for each requested condition."""
        node = self
        while node.condition is not None:
            node = node._child(_condition_bit(read(node.condition)))
        return None if node.unresolved else node.label


@dataclass(frozen=True)
class ConditionExecution(Exportable):
    """One runtime step of an executed condition tree. Never a formal answer."""

    status: str
    label: str | None = None
    next_condition: int | None = None
    reason: str | None = None
    read: tuple[str, ...] = ()
    reused: tuple[str, ...] = ()
    spent: int = 0
    scope: tuple | None = None


class ConditionSession:
    """Execute a condition tree inside an InquirySession's read/evidence chain.

    Condition numbers bind to domain axis keys. Answers already recorded by the
    session (or supplied as facts) are reused at zero cost; new answers go
    through the session reader and become ordinary observations. Execution never
    calls the projection planner or changes a formal answer. The binding is
    scoped to one app version, subject and revision; a different scope makes the
    previous state unavailable until the caller rebinds.
    """

    def __init__(self, session, reduction, bindings):
        self._session = session
        self._reduction = reduction
        if not isinstance(bindings, Mapping) or not bindings:
            raise ValueError("bindings must map condition numbers to axis keys")
        for question, axis_key in bindings.items():
            if type(question) is not int or question < 0:
                raise ValueError("condition numbers must be non-negative integers")
            if not isinstance(axis_key, str) or not axis_key.strip():
                raise ValueError("bound axis keys must be non-empty text")
        self._bindings = dict(bindings)
        task = session._last_task
        self._scope = (getattr(session._app, "version", None),
                       task.subject if task else None,
                       task.revision if task else None)
        self._epoch = session._evidence_epoch
        self._answers = {}
        self._stale_reason = None

    @property
    def scope(self):
        return self._scope

    def _current_scope(self):
        task = self._session._last_task
        return (getattr(self._session._app, "version", None),
                task.subject if task else None,
                task.revision if task else None)

    def advance(self, answers=None, *, read_budget=None):
        """Read to the next stop. The per-call budget excludes cached observations."""
        if not self._session._lock.acquire(blocking=False):
            raise RuntimeError("同一会话的上一轮核查尚未完成")
        try:
            return self._advance(answers, read_budget)
        finally:
            self._session._lock.release()

    def _changed(self):
        return (self._epoch is not self._session._evidence_epoch
                or self._current_scope() != self._scope)

    def _contradicted(self, question, bit):
        key = self._bindings[question]
        obs = self._session._observations.get(key)
        value = self._session._facts.get(key)
        return ((obs is not None and (obs.status != "known" or _condition_bit(obs.value) != bit))
                or (value is not None and _condition_bit(value) != bit))

    def _advance(self, answers, read_budget):
        from ..contracts import Observation
        if read_budget is not None and (type(read_budget) is not int or read_budget < 0):
            raise ValueError("read_budget must be a nonnegative integer")
        if self._changed():
            self._stale_reason = "scope_changed"
        if self._stale_reason:
            return ConditionExecution("stale", reason=self._stale_reason, scope=self._scope)
        if answers is not None:
            if not isinstance(answers, Mapping):
                raise TypeError("answers must be a mapping from condition number to bit")
            checked = {}
            for question, bit in answers.items():
                if type(question) is not int or question not in self._bindings:
                    raise ValueError("answer refers to an unbound condition")
                checked[question] = _condition_bit(bit)
                if self._answers.get(question, bit) != bit:
                    raise ValueError("condition changed within the same revision")
                if self._contradicted(question, bit):
                    raise ValueError("condition contradicts a recorded observation")
            self._answers.update(checked)
        session = self._session
        node = self._reduction.tree
        read, reused, spent = [], [], 0

        def stop(status, reason=None, label=None):
            return ConditionExecution(status, label, node.condition, reason,
                                      tuple(read), tuple(reused), spent, self._scope)

        while node.condition is not None:
            question = node.condition
            if question in self._answers:
                # Another binding may have obtained actual evidence since this
                # branch took an answer supplied only to this binding.
                if self._contradicted(question, self._answers[question]):
                    self._stale_reason = "evidence_changed"
                    return stop("stale", self._stale_reason)
                node = node._child(self._answers[question])
                continue
            if question not in self._bindings:
                return stop("unbound", "no_axis_binding")
            key = self._bindings[question]
            axis = session._app.axes.get(key)
            if axis is None:
                return stop("unbound", "axis_not_registered")
            obs = session._observations.get(key)
            if obs is None and session._facts.get(key) is not None:
                obs = Observation("known", session._facts[key], session._last_task.subject)
            if obs is not None:
                reused.append(key)
            else:
                if session._reader is None:
                    return stop("needs_evidence", "no_reader")
                if read_budget is not None and spent + axis.cost > read_budget:
                    return stop("read_limit", "budget_exhausted")
                obs = session._reader(session._last_task, axis)
                if not isinstance(obs, Observation):
                    raise TypeError("reader must return an Observation")
                read.append(key)
                spent += axis.cost
                if self._changed():
                    self._stale_reason = "scope_changed"
                    return stop("stale", self._stale_reason)
                if obs.status == "known":
                    _condition_bit(obs.value)  # Never cache an invalid condition.
                session._observations[key] = obs
            if obs.status != "known":
                return stop(obs.status, "condition_observation_" + obs.status)
            self._answers[question] = _condition_bit(obs.value)
            node = node._child(self._answers[question])
        if node.unresolved or node.label is None:
            return stop("unresolved", "unresolved_branch")
        return stop("settled", label=node.label)


@dataclass(frozen=True)
class ConditionReduction(Exportable):
    """Fixed and adaptive ways to preserve a relation."""

    objective: str
    status: str
    projected: tuple[int, ...]
    all_conditions: tuple[int, ...]
    retained: tuple[int, ...]
    omitted: tuple[int, ...]
    outcomes: tuple[ConditionOutcome, ...]
    groups: tuple[ConditionGroup, ...]
    tree: ConditionTree
    candidates: int
    search_limit: int
    min_support: int
    fixed_cost: int
    adaptive_cost: int
    fixed_average: float
    adaptive_average: float
    validation_conflicts: tuple[int, ...] = ()
    unsupported_outcomes: tuple[int, ...] = ()
    tree_states: int = 0
    tree_complete: bool = True
    validation_independence: str = "unknown"
    validation_source: str = "unlabelled"
    fit_partition: PartitionIdentity | None = field(default=None, metadata={"optional": True})
    validation_partition: PartitionIdentity | None = field(default=None, metadata={"optional": True})
    validation_basis: str = "unknown"
    sample_digest: str | None = field(default=None, metadata={"optional": True})

    def next_condition(self, observed):
        """Choose the next condition from already recorded branch answers."""
        return self.tree.next_condition(observed)

    def label_for(self, observed):
        """Resolve the preserved relation when the selected branch is complete."""
        return self.tree.label_for(observed)

    @property
    def fingerprint(self):
        return fingerprint(self.to_dict())

    def candidate(self, key, value, cost=None, source_scope=None):
        """Turn this frozen reduction into an item for the condition budget."""
        return condition_candidate(key, self, value, cost, source_scope=source_scope)


@dataclass(frozen=True)
class ConditionCandidate(Exportable):
    """A condition tree with an externally supplied calibrated benefit."""

    key: str
    cost: int
    value: float
    status: str
    objective: str
    retained: tuple[int, ...]
    adaptive_average: float
    source_scope: str | None = field(default=None, metadata={"optional": True})
    reduction_fingerprint: str | None = field(default=None, metadata={"optional": True})
    # Provenance for a generated value. "caller" means the value was supplied
    # explicitly and is NOT evidence of real detection benefit.
    value_formula: str = field(default="caller", metadata={"optional": True})
    value_partitions: tuple[str, ...] = field(default=(), metadata={"optional": True})
    value_support: int = field(default=0, metadata={"optional": True})
    value_uncertainty: float | None = field(default=None, metadata={"optional": True})

    def __post_init__(self):
        if not isinstance(self.key, str) or not self.key.strip():
            raise ValueError("候选标识不能为空")
        if type(self.cost) is not int or self.cost < 1:
            raise ValueError("候选成本需要正整数")
        if type(self.value) not in (int, float) or not isfinite(self.value) or self.value < 0:
            raise ValueError("候选收益需要非负有限数值")
        if not isinstance(self.status, str) or not self.status.strip():
            raise ValueError("候选状态不能为空")
        if not isinstance(self.objective, str) or not self.objective.strip():
            raise ValueError("候选目标不能为空")
        if (not isinstance(self.retained, tuple)
                or any(type(q) is not int or q < 0 for q in self.retained)):
            raise ValueError("保留条件必须是非负整数元组")
        if type(self.adaptive_average) not in (int, float) or self.adaptive_average < 0:
            raise ValueError("自适应平均成本必须非负")
        if type(self.value_support) is not int or self.value_support < 0:
            raise ValueError("收益支持量必须是非负整数")
        if self.value_uncertainty is not None and (
                type(self.value_uncertainty) not in (int, float)
                or not isfinite(self.value_uncertainty) or self.value_uncertainty < 0):
            raise ValueError("收益不确定性必须是非负有限数值")

    @property
    def fingerprint(self):
        return fingerprint({
            "key": self.key,
            "cost": self.cost,
            "value": self.value,
            "status": self.status,
            "objective": self.objective,
            "retained": self.retained,
            "adaptive_average": self.adaptive_average,
            "source_scope": self.source_scope,
            "reduction_fingerprint": self.reduction_fingerprint,
            "value_formula": self.value_formula,
            "value_partitions": self.value_partitions,
            "value_support": self.value_support,
            "value_uncertainty": self.value_uncertainty,
        })

    @property
    def candidate_fingerprint(self):
        return self.fingerprint


@dataclass(frozen=True)
class ConditionPlan(Exportable):
    """An exact, deterministic allocation of a condition-check budget."""

    budget: int
    candidates: tuple[ConditionCandidate, ...]
    selected: tuple[str, ...]
    spent: int
    value: float
    reasons: tuple[tuple[str, str], ...]
    states: int
    complete: bool


def condition_candidate(key, reduction, value, cost=None, source_scope=None):
    """Create a budget item without inferring benefit from held-out labels."""
    if not isinstance(reduction, ConditionReduction):
        raise TypeError("reduction 必须是 ConditionReduction")
    if not isinstance(key, str) or not key.strip():
        raise ValueError("候选标识不能为空")
    if type(value) not in (int, float) or not isfinite(value) or value < 0:
        raise ValueError("候选收益需要非负有限数值")
    if cost is None:
        cost = max(1, ceil(reduction.adaptive_average))
    if type(cost) is not int or cost < 1:
        raise ValueError("候选成本需要正整数")
    if source_scope is not None and (not isinstance(source_scope, str) or not source_scope.strip()):
        raise ValueError("候选来源范围必须是非空文本")
    return ConditionCandidate(key, cost, float(value), reduction.status,
                              reduction.objective, reduction.retained,
                              reduction.adaptive_average, source_scope,
                              reduction.fingerprint)


def calibrate_candidate(key, reduction, *, cost=None, source_scope=None):
    """Derive a candidate benefit from a frozen reduction's validation cells.

    The value is computed only from the fit/validation material already sealed
    inside ``reduction``. Held-out labels, the caller's expectations and the
    allocation result never enter this function. The formula is deliberately
    simple and replayable: the support-weighted share of validation cells whose
    direction agrees with the fit, times the distinction the retained
    conditions add (fewer groups on the same table means more information).
    A candidate is marked unavailable when the reduction reports direction
    conflicts, insufficient support, an incomplete search, or when the value
    interval crosses zero.
    """
    if not isinstance(reduction, ConditionReduction):
        raise TypeError("calibration requires a ConditionReduction")
    if not isinstance(key, str) or not key.strip():
        raise ValueError("候选标识不能为空")
    status = reduction.status
    if reduction.validation_independence == "overlap" \
            or reduction.validation_conflicts or reduction.unsupported_outcomes \
            or not reduction.tree_complete or status not in ("ready", "validated"):
        status = "unavailable"
    # Support-weighted agreement between fit and validation directions.
    total = 0
    agreed = 0
    for cell in reduction.outcomes:
        support = max(1, cell.validation_support or cell.fit_support)
        total += support
        if cell.validation_sign is None or cell.fit_sign == cell.validation_sign:
            agreed += support
    valuation = Fraction(agreed, total) if total else Fraction(0)
    # Distinction: full Cartesian cells over the retained outcomes vs groups.
    full_cells = len(reduction.outcomes)
    groups = max(1, len(reduction.groups))
    distinction = Fraction(full_cells, groups) if groups else Fraction(0)
    raw = valuation * distinction
    # An unusable candidate carries no benefit, so callers that read value
    # without checking status cannot accidentally rank it as evidence.
    value = float(raw) if status != "unavailable" else 0.0
    if value <= 0:
        status = "unavailable"
    # Uncertainty: coarser when validation support is thin.
    min_support = min((cell.validation_support or cell.fit_support)
                      for cell in reduction.outcomes) if reduction.outcomes else 0
    uncertainty = (1.0 / min_support) if min_support else None
    if uncertainty is None or value <= uncertainty:
        status, value = "unavailable", 0.0
    partitions = ("fit",) if reduction.validation_basis == "fit_only" else ("fit", "validation")
    if source_scope is not None and (not isinstance(source_scope, str) or not source_scope.strip()):
        raise ValueError("候选来源范围必须是非空文本")
    candidate_cost = cost if cost is not None else max(1, ceil(reduction.adaptive_average))
    if type(candidate_cost) is not int or candidate_cost < 1:
        raise ValueError("候选成本需要正整数")
    return ConditionCandidate(
        key, candidate_cost, value, status, reduction.objective, reduction.retained,
        reduction.adaptive_average, source_scope, reduction.fingerprint,
        value_formula="validation_agreement_times_distinction",
        value_partitions=partitions,
        value_support=total,
        value_uncertainty=uncertainty,
    )


def plan_conditions(candidates, budget, *, search_limit=10000):
    """Allocate a dimension-check budget by calibrated values and explicit costs.

    Only ready or validated trees with a complete search can enter the plan.
    The caller supplies the value, which keeps held-out labels outside the
    planner. An incomplete dynamic program selects nothing and reports the
    search limit instead of claiming an optimum.
    """
    if type(budget) is not int or budget < 0:
        raise ValueError("budget 需要非负整数")
    if type(search_limit) is not int or search_limit < 1:
        raise ValueError("search_limit 需要正整数")
    candidates = tuple(candidates)
    if any(not isinstance(x, ConditionCandidate) for x in candidates):
        raise TypeError("candidates 必须由 ConditionCandidate 组成")
    keys = tuple(x.key for x in candidates)
    if len(set(keys)) != len(keys):
        raise ValueError("候选标识不能重复")
    reasons = {x.key: x.status for x in candidates}
    eligible = []
    for index, candidate in enumerate(candidates):
        if candidate.status not in ("ready", "validated"):
            continue
        if candidate.value <= 0:
            reasons[candidate.key] = "no_gain"
        elif candidate.cost > budget:
            reasons[candidate.key] = "deferred"
        elif not candidate.adaptive_average >= 0:
            reasons[candidate.key] = "invalid_cost"
        elif candidate.status in ("ready", "validated"):
            eligible.append((index, candidate))
    states = {0: (Fraction(0), ())}
    work = 0
    for index, candidate in eligible:
        work += len(states)
        if work > search_limit:
            for _, item in eligible:
                reasons[item.key] = "search_limit"
            return ConditionPlan(budget, candidates, (), 0, 0.,
                                 tuple(sorted(reasons.items())), work, False)
        value = Fraction(str(candidate.value))
        for paid, (score, chosen) in tuple(states.items()):
            total = paid + candidate.cost
            if total > budget:
                continue
            proposal = (score + value, chosen + (candidate.key,))
            old = states.get(total)
            if old is None or (-proposal[0], proposal[1]) < (-old[0], old[1]):
                states[total] = proposal
    spent = min(states, key=lambda paid: (-states[paid][0], paid, states[paid][1]))
    selected = states[spent][1]
    for candidate in candidates:
        if candidate.key in selected:
            reasons[candidate.key] = "selected"
        elif reasons[candidate.key] in ("ready", "validated"):
            reasons[candidate.key] = "deferred"
    return ConditionPlan(budget, candidates, selected, spent,
                         float(states[spent][0]), tuple(sorted(reasons.items())),
                         work, True)


def _cell_index(cuts, assignment):
    index = 0
    for cut in cuts:
        index = 2*index + assignment[cut.question]
    return index


def _supports(table, sample, projected, remaining):
    """Return the minimum source-cell support for each relation outcome."""
    cuts = tuple(table.cuts)
    counts = tuple(getattr(table, sample + "_counts"))
    if len(counts) != 1 << len(cuts):
        raise ValueError("条件表必须是完整二分格表")
    supports = []
    for bits in product((0, 1), repeat=len(remaining)):
        assignment = dict(zip(remaining, bits, strict=True))
        cells = []
        for high in product((0, 1), repeat=len(projected)):
            full = assignment | dict(zip(projected, high, strict=True))
            cells.append(_cell_index(cuts, full))
        supports.append(min(counts[i] for i in cells))
    return tuple(supports)


def _axis(table, sample, projected):
    axis = table.relation(sample)
    for question in projected:
        axis = axis.project(question)
    return axis


def _validate_input(fit_table, validation_table, projected, objective, min_support,
                    search_limit):
    if objective not in ("exact", "sign", "validated"):
        raise ValueError("objective 必须是 exact、sign 或 validated")
    if type(min_support) is not int or min_support < 1:
        raise ValueError("min_support 必须是正整数")
    if type(search_limit) is not int or search_limit < 1:
        raise ValueError("search_limit 必须是正整数")
    if validation_table is not None and tuple(fit_table.cuts) != tuple(validation_table.cuts):
        raise ValueError("拟合表和验证表必须使用相同切分")
    numbers = tuple(c.question for c in fit_table.cuts)
    if len(set(numbers)) != len(numbers):
        raise ValueError("条件题号不能重复")
    projected = tuple(projected)
    if len(set(projected)) != len(projected) or any(q not in numbers for q in projected):
        raise ValueError("投影题号必须来自条件表且不能重复")
    if len(fit_table.fit_counts) != 1 << len(numbers):
        raise ValueError("拟合表必须是完整二分格表")
    validation_source = validation_table or fit_table
    if len(validation_source.validation_counts) != 1 << len(numbers):
        raise ValueError("验证表必须是完整二分格表")
    return projected


def _groups(outcomes, remaining, retained, key):
    positions = tuple(remaining.index(q) for q in retained)
    grouped = defaultdict(list)
    for i, outcome in enumerate(outcomes):
        grouped[tuple(outcome.bits[p] for p in positions)].append(i)
    result = []
    for code, indices in sorted(grouped.items()):
        labels = {key(i) for i in indices}
        if len(labels) != 1:
            return None
        support = min(outcomes[i].fit_support for i in indices)
        result.append(ConditionGroup(code, _label(next(iter(labels))), tuple(indices), support))
    return tuple(result)


class _TreeLimit(Exception):
    pass


def _sequential_tree(outcomes, remaining, key, weights, costs):
    def visit(indices, position):
        labels = {key(i) for i in indices}
        if len(labels) == 1:
            return ConditionTree(None, indices, _label(next(iter(labels))))
        if position >= len(remaining):
            return ConditionTree(None, indices, None, (), 0, 1, True)
        question = remaining[position]
        bit_position = remaining.index(question)
        low = tuple(i for i in indices if outcomes[i].bits[bit_position] == 0)
        high = tuple(i for i in indices if outcomes[i].bits[bit_position] == 1)
        if not low or not high:
            return visit(indices, position+1)
        children = []
        for bit, branch in ((0, low), (1, high)):
            if branch:
                children.append((bit, visit(branch, position+1)))
        cost = (costs[question] * sum(weights[i] for i in indices)
                + sum(child.query_cost for _, child in children))
        leaves = sum(child.leaves for _, child in children)
        return ConditionTree(question, indices, None, tuple(children), cost, leaves)
    return visit(tuple(range(len(outcomes))), 0)


def _build_tree(outcomes, remaining, key, search_limit, *, costs=None):
    if costs is None:
        costs = dict.fromkeys(remaining, 1)
    weights = tuple(max(1, x.fit_support) for x in outcomes)
    all_indices = tuple(range(len(outcomes)))
    states = 0

    def signature(node):
        return (node.condition, tuple((bit, signature(child)) for bit, child in node.children),
                node.label)

    @lru_cache(maxsize=None)
    def solve(indices, available):
        nonlocal states
        if states >= search_limit:
            raise _TreeLimit
        states += 1
        labels = {key(i) for i in indices}
        if len(labels) == 1:
            node = ConditionTree(None, indices, _label(next(iter(labels))))
            return node, (0, 1, signature(node))
        choices = []
        for question in available:
            position = remaining.index(question)
            low = tuple(i for i in indices if outcomes[i].bits[position] == 0)
            high = tuple(i for i in indices if outcomes[i].bits[position] == 1)
            if not low or not high:
                continue
            rest = tuple(q for q in available if q != question)
            left, _ = solve(low, rest)
            right, _ = solve(high, rest)
            cost = costs[question] * sum(weights[i] for i in indices) + left.query_cost + right.query_cost
            leaves = left.leaves + right.leaves
            node = ConditionTree(question, indices, None, ((0, left), (1, right)),
                                 cost, leaves)
            choices.append((cost, leaves, question, signature(node), node))
        if not choices:
            node = ConditionTree(None, indices, None, (), 0, 1, True)
            return node, (0, 1, signature(node))
        _, _, _, _, node = min(choices, key=lambda item: item[:4])
        return node, (node.query_cost, node.leaves, signature(node))

    try:
        tree = solve(all_indices, tuple(remaining))[0]
        return tree, states, True
    except _TreeLimit:
        return _sequential_tree(outcomes, remaining, key, weights, costs), states, False


def reduce_conditions(fit_table, validation_table=None, *, projected=(),
                      objective="sign", min_support=4, search_limit=10000,
                      allow_internal_validation=False):
    """Reduce conditions while preserving an exact value, its sign, or validated signs.

    The reduction never reads new evidence. It only groups cells from a frozen
    RiskTable and returns an adaptive tree over the same recorded conditions.
    ``validated`` needs independent partition identity unless the caller
    explicitly accepts internal consistency checks.
    """
    projected = _validate_input(fit_table, validation_table, projected, objective,
                                min_support, search_limit)
    fit_axis = _axis(fit_table, "fit", projected)
    validation_source = validation_table or fit_table
    val_axis = _axis(validation_source, "validation", projected)
    if type(allow_internal_validation) is not bool:
        raise TypeError("allow_internal_validation must be a boolean")
    independence, independence_source, basis = fit_table.validation_evidence(validation_source)
    samples = (fit_table.fit_sample_ids, validation_source.validation_sample_ids)
    remaining = tuple(fit_axis.remaining)
    fit_support = _supports(fit_table, "fit", projected, remaining)
    val_support = _supports(validation_source, "validation", projected, remaining)
    outcomes = tuple(
        ConditionOutcome(
            tuple((i >> (len(remaining)-j-1)) & 1 for j in range(len(remaining))),
            float(fit_axis._exact[i]),
            float(val_axis._exact[i]),
            _sign(fit_axis._exact[i]),
            _sign(val_axis._exact[i]),
            fit_support[i], val_support[i], fit_axis._exact[i], val_axis._exact[i],
        )
        for i in range(len(fit_axis._exact))
    )
    conflicts = tuple(i for i, x in enumerate(outcomes)
                      if x.validation_sign is not None and x.fit_sign != x.validation_sign)
    unsupported = tuple(i for i, x in enumerate(outcomes)
                        if x.fit_support < min_support
                        or (x.validation_support is not None and x.validation_support < min_support))
    if objective == "exact":
        key = lambda i: outcomes[i]._fit_exact
    elif objective == "sign":
        key = lambda i: outcomes[i].fit_sign
    else:
        key = lambda i: (outcomes[i].fit_sign, outcomes[i].validation_sign)

    fallback = tuple(remaining)
    groups = _groups(outcomes, remaining, fallback, key)
    if groups is None:
        raise AssertionError("完整条件必须能区分每个二分格")
    status = "validated" if objective == "validated" else "ready"
    independence_ok = (independence == "independent"
                       or allow_internal_validation and independence == "internal")
    if objective == "validated" and not independence_ok:
        status = {"internal": "validation_internal", "overlap": "validation_overlap"}.get(
            independence, "validation_independence_unknown")
    if unsupported:
        status = "insufficient_support"
    elif objective == "validated" and conflicts:
        status = "validation_conflict"
    candidates = 0
    retained = fallback
    blocked = (objective == "validated"
               and (conflicts or not independence_ok))
    if not unsupported and not blocked:
        found = None
        for size in range(len(remaining)+1):
            for subset in combinations(remaining, size):
                candidates += 1
                if candidates > search_limit:
                    found = None
                    break
                candidate = _groups(outcomes, remaining, subset, key)
                if candidate is None:
                    continue
                score = (len(subset), len(candidate), subset)
                if found is None or score < found[0]:
                    found = score, subset, candidate
            if candidates > search_limit or found is not None:
                break
        if candidates > search_limit:
            status = "search_limit"
        elif found is not None:
            _, retained, groups = found
    tree, tree_states, tree_complete = _build_tree(outcomes, remaining, key, search_limit)
    if not tree_complete and status in ("ready", "validated"):
        status = "search_limit"
        retained = fallback
        groups = _groups(outcomes, remaining, fallback, key)
    total_weight = sum(max(1, x.fit_support) for x in outcomes)
    fixed_cost = len(retained)*total_weight
    return ConditionReduction(
        objective, status, projected, tuple(remaining), tuple(retained),
        tuple(q for q in remaining if q not in retained), outcomes, groups, tree,
        min(candidates, search_limit), search_limit, min_support, fixed_cost,
        tree.query_cost, fixed_cost/total_weight if total_weight else 0,
        tree.query_cost/total_weight if total_weight else 0,
        conflicts, unsupported, tree_states, tree_complete,
        independence, independence_source, fit_table.fit_partition,
        validation_source.validation_partition, basis,
        fingerprint(samples) if any(samples) else None,
    )
