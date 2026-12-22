"""Ask what distinguishes remaining reference cases, without certifying a label."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from typing import Mapping

from ...discovery import Projection, Record, propose
from ...theory import Hypothesis, Schema, hypotheses
from ..contracts import Exportable, Limits, Observation, frozen, name
from ..retention import stages


@dataclass(frozen=True)
class InquiryGap(Exportable):
    goal: str
    reason: str
    dependencies: tuple[str, ...] = ()


def inquiry_gaps(outcome):
    """Read only the chosen review. A shared principle is a lead, not a refutation."""
    result = outcome.result
    if result is None or result.status not in (
            "resolved", "needs_evidence", "needs_confirmation", "no_candidate"):
        return ()
    found = {}
    if outcome.preservation is not None and outcome.preservation.version == result.version:
        pending = defaultdict(list)
        for gap in outcome.preservation.gaps:
            pending[gap.goal].append(gap)
        for goal, gaps in pending.items():
            # An unknown provenance alone calls for registration, not a vote.
            reason = "missing" if any(g.status == "missing" for g in gaps) else "unknown"
            keys = tuple(sorted({g.premise for g in gaps if g.status == reason}))
            found[goal] = InquiryGap(goal, "premise_" + reason, keys)
    for a in result.audit:
        if a.goal in found:
            continue
        if a.goal in result.missing or a.status == "shared_sources":
            found[a.goal] = InquiryGap(a.goal, a.status)
            continue
        paths = [p for p in a.paths if p.status == "supported" and not p.route.seeds]
        used = [{step.principle.key for key in p.route.rules for step in stages(outcome.app.rules[key])}
                for p in paths]
        if len(used) > 1:
            common = set.intersection(*used)
            if common:
                found[a.goal] = InquiryGap(a.goal, "shared_principle", tuple(sorted(common)))
        elif len(used) == 1 and used[0]:
            found[a.goal] = InquiryGap(a.goal, "single_path", tuple(sorted(used[0])))
    return tuple(found.values())


@dataclass(frozen=True)
class ContrastStep:
    projection: Projection
    question: str
    basis: Hypothesis
    # Counts predicted for each observation outcome, grouped by proposed label.
    predictions: Mapping[str, Mapping[str, int]]
    gain: float
    requested: tuple[str, ...]
    estimated_cost: int
    read: tuple[str, ...]
    reused: tuple[str, ...]
    cost: int
    response: str | None


@dataclass(frozen=True)
class Investigation(Exportable):
    goal: str
    trigger: InquiryGap | None
    status: str
    steps: tuple[ContrastStep, ...]
    spent: int
    votes: Mapping[str, int]

    @property
    def majority(self):
        """A reference vote only. Never feed it to a rule as an observation."""
        return min(self.votes, key=lambda k: (-self.votes[k], k)) if self.votes else None


def _distribution(rows, projection):
    groups = defaultdict(Counter)
    for row in rows:
        groups[projection.read(row.fields)][row.label] += 1
    return groups


def _purity(counts):
    return Fraction(sum(n*n for n in counts.values()), sum(counts.values()))


def _gain(total, groups):
    # Weighted reduction in Gini impurity. Exact arithmetic makes identical
    # conditional label distributions score zero even for unequal group sizes.
    return (sum(_purity(c) for c in groups.values()) - _purity(total)) / sum(total.values())


class Contrast:
    """A bounded cache of projections fitted only to registered reference rows."""

    def __init__(self, schema, records, *, support=4):
        if not isinstance(schema, Schema) or schema.goal in schema.fields:
            raise ValueError("需要将目标与可观察字段分开登记的 Schema")
        if type(support) is not int or support < 1:
            raise ValueError("每个分支需要正整数条参考记录")
        self._schema = schema
        self._records = tuple(records)
        if not self.records or any(not isinstance(r, Record) for r in self.records):
            raise ValueError("需要非空的 Record 参考记录")
        self._ids = frozenset(name(r.uid) for r in self.records)
        if len(self._ids) != len(self.records):
            raise ValueError("参考记录编号重复")
        for r in self.records:
            name(r.label)
            if r.fields.keys() != schema.fields.keys():
                raise ValueError("参考记录与登记字段不一致")
        self._support = support
        self._order = {h.key: i for i, h in enumerate(hypotheses(schema))}
        self._options = lru_cache(maxsize=512)(self._fit)

    @property
    def schema(self):
        return self._schema

    @property
    def records(self):
        return self._records

    @property
    def support(self):
        return self._support

    def _fit(self, indices, original=None):
        rows = tuple(self.records[i] for i in indices)
        if original is not None:
            # During a challenge, separating two rival labels from each
            # other is not evidence for or against the original vote.
            rows = tuple(Record(r.uid, r.fields, str(int(r.label == original))) for r in rows)
        totals = Counter(r.label for r in rows)
        best = {}
        for candidate in propose(rows, (), self.schema, support=self.support, all_cuts=True):
            p, basis = candidate.rule, candidate.basis
            groups = _distribution(rows, p)
            gain = _gain(totals, groups)
            if gain <= 0:
                continue
            # Cost is identical for all cuts of one expression. Keep one.
            rank = -gain, p.threshold
            if basis.key not in best or rank < best[basis.key][0]:
                best[basis.key] = rank, p, basis, gain
        return tuple(item[1:] for item in best.values())

    def _choose(self, fit, app, archive, limits, *, spent=0, used=(), exclude=(), original=None):
        # Each numeric expression has at most n-1 cuts, each categorical one at most n.
        if len(fit)*len(self._order) > limits.search_limit:
            return None, "search_limit"
        choices = []
        skipped, unaffordable = False, False
        for projection, basis, gain in self._options(fit, original):
            if basis.key in used or any(k in exclude for k in projection.inputs):
                continue
            if any(k in archive and archive[k].status == "unknown" for k in projection.inputs):
                skipped = True
                continue
            cost = sum(app.axes[k].cost for k in projection.inputs if k not in archive)
            if limits.read_budget is not None and spent+cost > limits.read_budget:
                unaffordable = True
                continue
            rank = bool(cost), -gain/max(1, cost), cost, self._order[basis.key]
            choices.append((rank, projection, basis, gain))
        if not choices:
            return None, "read_limit" if unaffordable else "unknown" if skipped else "no_contrast"
        return min(choices, key=lambda c: c[0])[1:], None

    def _investigate(self, app, task, trigger, archive, facts, reader, limits, adaptive):
        if not isinstance(limits, Limits) or type(adaptive) is not bool:
            raise TypeError("需要 Limits 和布尔型 adaptive")
        goal = self.schema.goal
        if task is None or goal not in task.goals:
            raise ValueError("请先在当前会话核查同一目标")
        if task.subject in self._ids:
            raise ValueError("不能将当前对象本身作为参考记录")
        if (not self.schema.fields.keys() <= app.axes.keys()
                or not self.schema.fields.keys().isdisjoint(task.goals)
                or (app.domain and any(app.domain.fields[k] != f for k, f in self.schema.fields.items()))):
            raise ValueError("参考表必须使用当前领域已登记且口径一致的原始观察")
        steps, spent = [], 0

        def finish(status, rows=()):
            return Investigation(goal, trigger, status, tuple(steps), spent,
                                 frozen(Counter(r.label for r in rows)))

        if trigger is None:
            return finish("not_needed")
        if trigger.reason == "premise_unknown":
            return finish("needs_registration")

        initial = indices = tuple(range(len(self.records)))
        used = set()
        while True:
            rows = tuple(self.records[i] for i in indices)
            totals = Counter(r.label for r in rows)
            if len(totals) == 1:
                return finish("reference_agreement", rows)
            if len(steps) >= limits.rounds:
                return finish("round_limit", rows)
            fit = indices if adaptive else initial
            choice, status = self._choose(fit, app, archive, limits, spent=spent, used=used)
            if choice is None:
                return finish(status, rows)

            projection, basis, _ = choice
            used.add(basis.key)
            groups = _distribution(rows, projection)
            step, status = _read_step(app, task, archive, facts, reader, projection, basis,
                                      groups, _gain(totals, groups))
            steps.append(step)
            spent += step.cost
            if status == "needs_evidence":
                return finish(status, rows)
            if status == "unknown":
                continue
            if status != "known":
                return finish(status)
            indices = tuple(i for i in indices
                            if projection.read(self.records[i].fields) == step.response)


def _read_step(app, task, archive, facts, reader, projection, basis, groups, gain, *, preview=False):
    """Record predictions before any read. Charge only fields actually attempted."""
    predictions = frozen({key: frozen(v) for key, v in groups.items()})
    requested = tuple(k for k in projection.inputs if k not in archive)
    estimated = sum(app.axes[k].cost for k in requested)
    reused = tuple(k for k in projection.inputs if k in archive)
    read, price, response = [], 0, None
    status = "known"
    if preview or (reader is None and any(facts.get(k) is None for k in requested)):
        status = "needs_evidence"
    else:
        for k in requested:
            if facts.get(k) is not None:
                obs = Observation("known", facts[k], task.subject)
            else:
                obs = reader(task, app.axes[k])
            if not isinstance(obs, Observation):
                raise TypeError("读取器必须返回 Observation")
            read.append(k)
            price += app.axes[k].cost
            archive[k] = obs
            status = obs.status
            if status != "known":
                break
        if status == "known":
            response = projection.read({k: archive[k].value for k in projection.inputs})
            if response not in groups:
                status = "outside_reference"
    step = ContrastStep(projection, projection.question, basis, predictions, float(gain),
                        requested, estimated, tuple(read), reused, price, response)
    return step, status
