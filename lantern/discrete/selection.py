"""Compare small sets of grounded projections, including the empty model."""

from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
from math import comb

from ..discovery import Model, Projection, Score, propose


@dataclass(frozen=True)
class Level:
    """Best validation result using exactly this many available questions."""
    model: Model
    validation: Score
    evaluated: int

    @property
    def dimensions(self):
        return len(self.model.projections)


@dataclass(frozen=True)
class Balance:
    candidates: tuple[Projection, ...]
    levels: tuple[Level, ...]

    @property
    def frontier(self):
        best = -1
        kept = []
        for level in self.levels:
            if level.validation.correct > best:
                kept.append(level)
                best = level.validation.correct
        return tuple(kept)

    def choose(self, *, loss_pp=0):
        """Smallest set within loss_pp percentage points of peak validation accuracy."""
        if type(loss_pp) not in (int, float) or not 0 <= loss_pp <= 100:
            raise ValueError("允许损失应为 0 到 100 之间的百分点数")
        frontier = self.frontier
        peak = frontier[-1].validation
        # Compare integer counts with the requested decimal tolerance, without
        # rounding a displayed accuracy or subtracting two floating point rates.
        allowance = Fraction(str(loss_pp)) * peak.total / 100
        return next(level for level in frontier
                    if peak.correct - level.validation.correct <= allowance)

    @property
    def model(self):
        return self.choose().model


def _pool(train, schema, initial, relations, support, passes, max_depth=None):
    # Keep the supplied axes as options. Even if they already resolve the
    # target, a derived axis might replace several of them at once.
    pool = dict.fromkeys(initial)
    path = ()
    for _ in range(passes):
        options = propose(train, path, schema, relations=relations, support=support,
                          max_depth=max_depth)
        if not options:
            break
        for candidate in options:
            pool.setdefault(candidate.rule, None)
        # A second pass can, for example, split a third class at another
        # threshold. The path affects proposals only, never subset membership.
        path += (options[0].rule,)
    return tuple(pool)


def _rank(score):
    return -score.correct, score.unsupported, score.fields, score.questions


def _validate(train, validation, max_axes, budget, support, passes):
    ids = [r.uid for r in train + validation]
    if not train or not validation or len(set(ids)) != len(ids):
        raise ValueError("训练和验证材料应非空，编号唯一且不重叠")
    if any(type(x) is not int or x < 0 for x in (max_axes, budget)):
        raise ValueError("维度上限与提问次数应为非负整数")
    if any(type(x) is not int or x < 1 for x in (support, passes)):
        raise ValueError("最少样本数与候选生成轮数应为正整数")


def _evaluate(train, validation, schema, pool, max_axes, budget, max_fields, *,
              previous=None, on_fit=None):
    """Only evaluate new subsets when the pool grows. Preserve earlier ties."""
    old_size = len(previous.candidates) if previous else 0
    if previous and pool[:old_size] != previous.candidates:
        raise ValueError("增量搜索必须保留上一轮的选项和顺序")
    levels = []
    for k in range(min(max_axes, len(pool)) + 1):
        best = None
        if previous and k < len(previous.levels):
            best = previous.levels[k]
        for indexes in combinations(range(len(pool)), k):
            if previous and (not indexes or indexes[-1] < old_size):
                continue
            rules = tuple(pool[i] for i in indexes)
            model = Model(train, rules, budget, max_fields=max_fields, schema=schema)
            if on_fit is not None:
                on_fit(model)
            score = model.score(validation)
            if best is None or _rank(score) < _rank(best.validation):
                best = Level(model, score, 1)
        levels.append(Level(best.model, best.validation, comb(len(pool), k)))
    return Balance(pool, tuple(levels))


def balance(train, validation, schema, initial=(), *, max_axes=4, budget=3,
            max_fields=None, relations=True, support=4, passes=2, max_depth=None):
    """Fit a train-only pool and enumerate its subsets up to max_axes.

    Initial projections are removable. The budget limits questions on a
    single path, whereas max_axes limits the entire model. No test input is
    accepted. The guarantee is relative to this finite pool and planner.
    """
    train, validation = tuple(train), tuple(validation)
    _validate(train, validation, max_axes, budget, support, passes)
    pool = _pool(train, schema, initial, relations, support, passes, max_depth)
    return _evaluate(train, validation, schema, pool, max_axes, budget, max_fields)
