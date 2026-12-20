"""Discover, validate and re-use discrete projections without a model service."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from itertools import combinations
from math import isfinite, pi
from types import MappingProxyType
from typing import Mapping

from .core import Axis, Case, Decision, Space
from .theory import Hypothesis, Moment, direction_class, hypotheses


@dataclass(frozen=True)
class Record:
    uid: str
    fields: Mapping[str, object]
    label: str

    def __post_init__(self):
        if not self.uid or not self.label:
            raise ValueError("每份材料需要独立编号和结果")
        object.__setattr__(self, "fields", MappingProxyType(dict(self.fields)))


def _number(v):
    return type(v) in (float, int) and isfinite(v)


def _step(x):
    return _number(x) and x > 0 and x == int(x)


def _quantity(key, fields):
    if isinstance(key, Moment):
        load, arm = fields.get(key.load), fields.get(key.arm)
        if _step(load) and _step(arm):
            return int(load) * int(arm)
        return None
    return fields.get(key)


@dataclass(frozen=True)
class Projection:
    """A small, closed grammar. No generated source code is executed."""
    op: str
    left: str | Moment
    right: str | Moment = ""
    threshold: float | str | None = None

    def __post_init__(self):
        numeric = {"cut", "ratio", "difference", "work", "circularity"}
        if self.op not in {"value", "is", "before", "orientation", "order"} | numeric:
            raise ValueError("不支持的投影操作")
        if not self.left or bool(self.right) != (self.op not in {"value", "is", "cut"}):
            raise ValueError("字段数与操作不符")
        if self.op == "is":
            if not isinstance(self.threshold, str):
                raise ValueError("类别条件需要文本")
        elif self.op in numeric:
            if not _number(self.threshold):
                raise ValueError("数值条件需要有限阈值")
        elif self.threshold is not None:
            raise ValueError("该操作不使用阈值")

    @property
    def inputs(self):
        names = []
        for term in (self.left, self.right):
            if isinstance(term, Moment):
                names.extend((term.load, term.arm))
            elif term:
                names.append(term)
        return tuple(dict.fromkeys(names))

    @property
    def question(self):
        x, y = self.left, self.right
        if self.op == "value":
            return f"{x}是什么？"
        if self.op == "is":
            return f"{x}是{self.threshold}吗？"
        if self.op == "before":
            return f"{x}是否不晚于{y}？"
        if self.op == "orientation":
            return f"{x}和{y}的方向组合在坐标轴反转下属于哪一组？"
        if self.op == "order":
            return f"{x}与{y}，哪一项更大，还是相等？"
        expr = {"cut": x, "ratio": f"{x} ÷ {y}", "difference": f"{x} − {y}",
                "work": f"{x} × {y}（J）", "circularity": f"4π × {x} ÷ {y}²"}[self.op]
        return f"{expr} ≤ {self.threshold:.7g}？"

    def measure(self, fields):
        x = _quantity(self.left, fields)
        if x is None or x == "":
            return None
        if self.op in ("value", "is"):
            return str(x)
        if self.op == "cut":
            return x if _number(x) else None
        y = _quantity(self.right, fields)
        if self.op == "order":
            if not (_step(x) and _step(y)):
                return None
            return "前者大" if x > y else ("后者大" if x < y else "相等")
        if self.op == "before":
            if not (type(x) is date and type(y) is date):
                return None
            return x <= y
        if not (_number(x) and _number(y)):
            return None
        if self.op == "orientation":
            if x == 0 or y == 0:
                return None
            group = direction_class(1 if v > 0 else -1 for v in (x, y))
            return "".join("+" if s > 0 else "-" for s in group)
        if self.op in ("ratio", "circularity"):
            if min(x, y) <= 0:
                return None
            z = x / y
            if self.op == "circularity":
                z = 4 * pi * z / y
                if z > 1 + 1e-10:
                    return None
        elif self.op == "work":
            z = x * y
        else:
            z = x - y
        return z if isfinite(z) else None

    def read(self, fields):
        x = self.measure(fields)
        if x is None or self.op in ("value", "orientation", "order"):
            return x
        if self.op == "is":
            yes = x == self.threshold
        elif self.op == "before":
            yes = x
        else:
            yes = x <= self.threshold
        return "是" if yes else "否"


@dataclass(frozen=True)
class Prediction:
    decision: Decision
    trace: tuple[tuple[Projection, str | None], ...]

    @property
    def majority(self):
        votes = self.decision.votes
        return min(votes, key=lambda k: (-votes[k], k)) if votes else None


@dataclass(frozen=True)
class Score:
    total: int
    correct: int
    unanimous: int
    unanimous_correct: int
    unsupported: int
    questions: int
    fields: int

    @property
    def accuracy(self):
        return self.correct / self.total


class Model:
    """Freeze a projection set and estimate its joint table only on train."""

    def __init__(self, train, projections, budget, *, max_fields=None, schema=None):
        self.projections = tuple(projections)
        self.budget = budget
        self.max_fields = max_fields
        self.schema = schema
        self.grounding = MappingProxyType({})
        if schema is not None:
            allowed = {h.key: h for h in hypotheses(schema)}
            bindings = {}
            for p in self.projections:
                if p.op == "value" and p.left in schema and schema.fields[p.left].role == "given":
                    continue
                h = allowed.get((p.op, p.left, p.right))
                if h is None:
                    raise ValueError(f"初始或新增维度缺少适用依据，无法使用 {p.question}")
                bindings[p] = h
            self.grounding = MappingProxyType(bindings)
        self._rules = {f"p{i}": p for i, p in enumerate(self.projections)}
        if not self._rules:
            self._rules = {"prior": None}
        axes = [Axis(k, p.question, fields=p.inputs)
                if p else Axis(k, "仅用训练分布") for k, p in self._rules.items()]
        counts = Counter()
        for row in train:
            vals = tuple(p.read(row.fields) if p else "常数" for p in self._rules.values())
            if None in vals:
                raise ValueError("训练材料缺少所需的原始字段")
            counts[vals, row.label] += 1
        self.space = Space(axes, [Case(dict(zip(self._rules, v)), y, n)
                                  for (v, y), n in counts.items()])
        self._policy = {}

    def predict(self, fields, *, reserve=0):
        seen, trace = {}, []
        while True:
            key = (reserve, tuple(seen.items()))
            if key not in self._policy:
                self._policy[key] = self.space.decide(seen, self.budget - len(seen),
                                                      max_fields=self.max_fields, reserve=reserve)
            step = self._policy[key]
            if step.next_axis is None:
                return Prediction(step, tuple(trace))
            k = step.next_axis.key
            p = self._rules[k]
            seen[k] = p.read(fields)
            trace.append((p, seen[k]))

    def score(self, records, *, reserve=0):
        n = correct = unanimous = right = unsupported = questions = fields = 0
        for r in records:
            prediction = self.predict(r.fields, reserve=reserve)
            n += 1
            correct += prediction.majority == r.label
            unanimous += prediction.decision.conclusion is not None
            right += prediction.decision.conclusion == r.label
            unsupported += not prediction.decision.votes
            questions += len(prediction.trace)
            fields += len({f for p, _ in prediction.trace for f in p.inputs})
        if not n:
            raise ValueError("评分集不能为空")
        return Score(n, correct, unanimous, right, unsupported, questions, fields)


def _groups(train, projections):
    buckets = defaultdict(list)
    for i, row in enumerate(train):
        buckets[tuple(p.read(row.fields) for p in projections)].append(i)
    return [group for group in buckets.values() if len({train[i].label for i in group}) > 1]


def _pairs(counts):
    n = sum(counts.values())
    return (n * n - sum(v * v for v in counts.values())) // 2


def _separation(train, groups, bits):
    """Count opposite-label pairs split, only within previously tied groups."""
    gain = separated = 0
    for group in groups:
        a, b = Counter(), Counter()
        for i in group:
            (a if bits[i] else b)[train[i].label] += 1
        if a and b:
            gain += max(a.values()) + max(b.values()) - max((a+b).values())
            separated += sum(a.values()) * sum(b.values()) - sum(n*b[k] for k,n in a.items())
    return gain, separated


@dataclass(frozen=True)
class Candidate:
    rule: Projection
    errors_removed: int
    pairs_split: int
    basis: Hypothesis


def propose(train, current, schema, *, relations=True, support=4, max_depth=None, all_cuts=False):
    """Only fit thresholds for forms licensed by the domain description."""
    forms = hypotheses(schema, relations=relations, max_depth=max_depth)
    groups = _groups(train, current)
    return _fit_forms(train, current, groups, forms, support, all_cuts=all_cuts)


def _fit_forms(train, current, groups, forms, support, *, all_cuts=False):
    if not groups:
        return []
    proposals = []

    def offer(h, p, bits):
        if p in current or min(sum(bits), len(bits) - sum(bits)) < support:
            return
        gain, split = _separation(train, groups, bits)
        if split:
            proposals.append(Candidate(p, gain, split, h))

    def numeric_rule(h):
        op, a, b = h.key
        expr = Projection(op, a, b, 0)
        values = [expr.measure(r.fields) for r in train]
        if None in values:
            return
        levels = sorted(set(values))
        mark = len(proposals)
        for lo, hi in zip(levels, levels[1:]):
            t = lo / 2 + hi / 2
            if not lo <= t < hi:
                t = lo
            offer(h, Projection(op, a, b, t), [x <= t for x in values])
        if not all_cuts and len(proposals) > mark:
            best = max(proposals[mark:], key=lambda c: (c.errors_removed, c.pairs_split))
            proposals[mark:] = [best]

    for h in forms:
        if h.op == "is":
            values = [r.fields.get(h.left) for r in train]
            if any(x is None or x == "" for x in values):
                continue
            # A separate branch per unique ID would memorize the training set.
            freq = Counter(str(x) for x in values)
            if len(freq) > 16:
                continue
            for v in sorted(freq):
                offer(h, Projection("is", h.left, threshold=v), [str(x) == v for x in values])
        elif h.op == "order":
            rule = Projection(*h.key)
            values = [rule.read(r.fields) for r in train]
            freq = Counter(values)
            if rule in current or None in freq or len(freq) < 2 or min(freq.values()) < support:
                continue
            gain = split = 0
            for group in groups:
                total, parts = Counter(), defaultdict(Counter)
                for i in group:
                    total[train[i].label] += 1
                    parts[values[i]][train[i].label] += 1
                gain += sum(max(v.values()) for v in parts.values()) - max(total.values())
                split += _pairs(total) - sum(_pairs(v) for v in parts.values())
            if split:
                proposals.append(Candidate(rule, gain, split, h))
        elif h.op in ("before", "orientation"):
            rule = Projection(*h.key)
            values = [rule.measure(r.fields) for r in train]
            if None not in values and len(set(values)) == 2:
                offer(h, rule, [v == values[0] for v in values])
        else:
            numeric_rule(h)
    # Do not merge different expressions just because they agree on train.
    return sorted(proposals, key=lambda c: (-c.errors_removed, -c.pairs_split, c.rule.question))


@dataclass(frozen=True)
class Trial:
    added: tuple[Projection, ...]
    score: Score


@dataclass(frozen=True)
class Round:
    pairs: int
    before: Score
    candidates: tuple[Candidate, ...]
    trials: tuple[Trial, ...]
    accepted: tuple[Projection, ...]


@dataclass(frozen=True)
class Discovery:
    model: Model
    rounds: tuple[Round, ...]


@dataclass(frozen=True)
class Probe:
    uid: str
    field: str
    original: object
    proposed: object
    first: str
    second: str


def distinguish(first, second, examples, editable, *, allowed=lambda fields: True):
    """Design a one-field intervention. Predictions are hypotheses, not labels."""
    examples = tuple(examples)
    for field in editable:
        values = tuple(dict.fromkeys(r.fields[field] for r in examples if field in r.fields))
        for row in examples:
            if field not in row.fields:
                continue
            a = first.predict(row.fields).decision.conclusion
            b = second.predict(row.fields).decision.conclusion
            if a is None or a != b:
                continue
            for value in values:
                if value == row.fields[field]:
                    continue
                alternate = {**row.fields, field: value}
                if not allowed(alternate):
                    continue
                u = first.predict(alternate).decision.conclusion
                v = second.predict(alternate).decision.conclusion
                if u is not None and v is not None and u != v:
                    return Probe(row.uid, field, row.fields[field], value, u, v)
    return None


def discover(train, validation, schema, initial=(), *, budget=3, max_new=3,
             min_gain=.02, relations=True, shortlist=12, pair_limit=6, support=4,
             max_fields=None):
    """Fit without access to test records. Preserve prior model if validation fails."""
    train, validation = tuple(train), tuple(validation)
    ids = [r.uid for r in train + validation]
    if not train or not validation or len(set(ids)) != len(ids):
        raise ValueError("训练和验证材料应非空，编号唯一且不重叠")
    if any(type(x) is not int or x < 0 for x in (budget, max_new, pair_limit)):
        raise ValueError("预算、维度上限和配对上限应为非负整数")
    if type(shortlist) is not int or type(support) is not int or min(shortlist, support) < 1:
        raise ValueError("候选数和最小样本数应为正整数")
    if not 0 <= min_gain <= 1:
        raise ValueError("最小收益须在 0 到 1 之间")
    # Freeze the design before computing any target frequencies. In particular
    # the marginal accuracy of a field is never a gate on a theoretical pair.
    forms = hypotheses(schema, relations=relations)
    current = tuple(initial)
    history = []
    def build(axes):
        return Model(train, axes, budget, max_fields=max_fields, schema=schema)

    model = build(current)
    while max_new > 0:
        all_fields = {name for p in current for name in p.inputs}
        if len(current) > budget or (max_fields is not None and len(all_fields) > max_fields):
            # If the policy cannot see every answer, evaluate new groupings
            # against the observations actually available within the budget.
            seen = defaultdict(list)
            for i, r in enumerate(train):
                seen[model.predict(r.fields).trace].append(i)
            groups = [g for g in seen.values() if len({train[i].label for i in g}) > 1]
        else:
            groups = _groups(train, current)
        pairs = sum(_pairs(Counter(train[i].label for i in g)) for g in groups)
        before = model.score(validation)
        options = tuple(_fit_forms(train, current, groups, forms, support)[:shortlist])
        trials = []
        accepted = ()
        for size in (1, 2):
            if size > max_new:
                break
            pool = options if size == 1 else options[:pair_limit]
            for batch in combinations(pool, size):
                added = tuple(c.rule for c in batch)
                score = build(current + added).score(validation)
                trials.append(Trial(added, score))
            # Try pairs only if a single axis did not pass. Preserve the model
            # on ties. The last evaluation partition never participates here.
            if trials:
                best = max(trials, key=lambda t: (t.score.correct, -t.score.unsupported,
                                                   -t.score.fields, -t.score.questions))
                gain = (best.score.correct - before.correct) / before.total
                if gain > 0 and gain >= min_gain:
                    accepted = best.added
                    break
        history.append(Round(pairs, before, options, tuple(trials), accepted))
        if not accepted:
            break
        current += accepted
        max_new -= len(accepted)
        model = build(current)
    return Discovery(model, tuple(history))
