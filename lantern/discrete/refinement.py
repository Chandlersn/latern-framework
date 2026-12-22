"""Expand constrained relations and revisit unresolved training paths."""

from collections import Counter, defaultdict
from dataclasses import dataclass

from ..discovery import Candidate, Model, Score, _fit_forms, _groups, _pairs
from .selection import Balance, _evaluate, _pool, _validate
from ..theory import hypotheses


@dataclass(frozen=True)
class Addition:
    candidate: Candidate
    origin: str
    rows: int


@dataclass(frozen=True)
class Cycle:
    search: Balance
    guide: Model
    training: Score
    ambiguous_paths: int
    pairs: int
    additions: tuple[Addition, ...]


@dataclass(frozen=True)
class Refinement:
    cycles: tuple[Cycle, ...]
    stop: str

    @property
    def result(self):
        return self.cycles[-1].search

    @property
    def model(self):
        return self.result.model

    def choose(self, *, loss_pp=0, keep_ties=False):
        """Optionally keep the earliest equally small, equally accurate solution."""
        best = self.result.choose(loss_pp=loss_pp)
        if keep_ties:
            for cycle in self.cycles:
                if best.dimensions >= len(cycle.search.levels):
                    continue
                early = cycle.search.levels[best.dimensions]
                if (early.validation.correct == best.validation.correct
                        and early.validation.unsupported <= best.validation.unsupported):
                    return early
        return best


def _conflicts(model, rows):
    paths = defaultdict(list)
    for row in rows:
        paths[model.predict(row.fields).trace].append(row)
    return [group for group in paths.values() if len({r.label for r in group}) > 1]


def _expand(train, groups, forms, pool, depth, support, per_round, max_fields):
    """Derive new relations even if no intermediate cut earned a place."""
    seen = set(pool)
    additions = []
    deeper = [h for h in forms if h.depth == depth]
    if deeper:
        for c in _fit_forms(train, (), _groups(train, ()), deeper, support):
            if c.rule in seen or (max_fields is not None and len(c.rule.inputs) > max_fields):
                continue
            additions.append(Addition(c, "relation", len(train)))
            seen.add(c.rule)

    local = []
    available = [h for h in forms if h.depth <= depth]
    for group in groups:
        if len(group) < 2 * support:
            continue
        for c in _fit_forms(group, (), [range(len(group))], available, support):
            if c.rule in seen or (max_fields is not None and len(c.rule.inputs) > max_fields):
                continue
            local.append(Addition(c, "path", len(group)))
    local.sort(key=lambda a: (-a.candidate.errors_removed, -a.candidate.pairs_split,
                              a.candidate.rule.question))
    used = 0
    for proposal in local:
        if used >= per_round:
            break
        rule = proposal.candidate.rule
        if rule in seen or any(rule.read(r.fields) is None for r in train):
            continue
        seen.add(rule)
        additions.append(proposal)
        used += 1
    return tuple(additions)


def refine(train, validation, schema, initial=(), *, budget=3, max_axes=4, max_fields=None,
           relations=True, support=4, passes=2, rounds=4, per_round=2, max_depth=None):
    """Grow the candidate set from training alone. Select via the validation frontier.

    The first pool includes one-step relationships. A new round can apply a
    licensed operation to earlier quantities and fit local thresholds inside
    mixed training paths. No validation error or test case steers the loop.
    """
    train, validation = tuple(train), tuple(validation)
    _validate(train, validation, max_axes, budget, support, passes)
    if type(rounds) is not int or rounds < 1 or type(per_round) is not int or per_round < 0:
        raise ValueError("总轮数应为正整数，每轮补充问题数应为非负整数")
    forms = hypotheses(schema, relations=relations, max_depth=max_depth)
    pool = _pool(train, schema, initial, relations, support, passes,
                 max_depth=0 if max_depth == 0 else 1)
    best = guide = previous = None
    additions = ()
    history = []

    def consider(model):
        nonlocal best, guide
        # The root risk is the fraction of training errors of the planned
        # policy. Counts are exact in Space until that final division.
        root = model.space.decide({}, budget, max_fields=max_fields)
        rank = (round(root.risk_after * len(train)), len(model.projections), root.expected_cost)
        if best is None or rank < best:
            best, guide = rank, model

    for depth in range(1, rounds + 1):
        search = _evaluate(train, validation, schema, pool, max_axes, budget, max_fields,
                           previous=previous, on_fit=consider)
        groups = _conflicts(guide, train)
        pairs = sum(_pairs(Counter(r.label for r in group)) for group in groups)
        history.append(Cycle(search, guide, guide.score(train), len(groups), pairs, additions))
        if max_axes == 0 or budget == 0 or max_fields == 0:
            stop = "budget"
            break
        additions = _expand(train, groups, forms, pool, depth + 1, support, per_round, max_fields)
        if not additions:
            stop = "resolved" if not groups else "no_candidate"
            break
        if depth == rounds:
            stop = "round_limit"
            break
        pool += tuple(a.candidate.rule for a in additions)
        previous = search
    return Refinement(tuple(history), stop)
