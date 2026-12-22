"""Review a reference vote without changing its path or certifying a label."""

from collections import Counter
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Mapping

from ..contracts import Exportable, Limits, frozen
from .contrast import ContrastStep, _distribution, _read_step


@dataclass(frozen=True)
class Exclusion(Exportable):
    number: int
    kept: Mapping[str, int]
    removed: Mapping[str, int]
    disappeared: tuple[str, ...]
    position: str | None


@dataclass(frozen=True)
class Withdrawal(Exportable):
    questions: tuple[int, ...]
    votes: Mapping[str, int]


@dataclass(frozen=True)
class Challenge(Exportable):
    scope: str
    status: str
    original: str | None = None
    exclusions: tuple[Exclusion, ...] = ()
    without: Mapping[str, Withdrawal] = field(default_factory=lambda: frozen({}))
    pivot: str | None = None
    step: ContrastStep | None = None

    @property
    def spent(self):
        return self.step.cost if self.step else 0

    @property
    def votes(self):
        if self.step is None or self.step.response is None:
            return frozen({})
        return self.step.predictions.get(self.step.response, frozen({}))

    @property
    def warning(self):
        if self.status == "favours_original":
            return False
        if self.status in ("opposed", "tie"):
            return True
        return None

    @property
    def outside_span(self):
        """Only already answered numeric predicates, before any additional question."""
        positions = [e.position for e in self.exclusions if e.position is not None]
        return any(p != "within" for p in positions) if positions else None


def _trace(steps, survivors, archive):
    for number, step in steps:
        kept = step.predictions[step.response]
        removed = Counter()
        for branch, counts in step.predictions.items():
            if branch != step.response:
                removed.update(counts)
        # Compare to the final subset. Export neither the subject's raw value
        # nor the extrema of potentially very small groups of reference rows.
        p = step.projection
        value = p.measure({k: archive[k].value for k in p.inputs})
        position = None
        if type(value) in (int, float):
            values = [p.measure(r.fields) for r in survivors]
            position = "below" if value < min(values) else "above" if value > max(values) else "within"
        yield Exclusion(number, kept, frozen(removed), tuple(sorted(removed.keys() - kept.keys())),
                        position)


def _withdraw(records, steps, original):
    """A row returns iff a withheld input occurs in every predicate it fails."""
    dependencies = {}
    for number, step in steps:
        for k in step.projection.inputs:
            dependencies.setdefault(k, []).append(number)
    returned = {k: [] for k in dependencies}
    kept = []
    for i, row in enumerate(records):
        common = None
        for _, step in steps:
            # An undefined reference measurement cannot satisfy a retained predicate.
            if step.projection.read(row.fields) != step.response:
                fields = set(step.projection.inputs)
                common = fields if common is None else common & fields
                if not common:
                    break
        if common is None:
            kept.append(i)
        else:
            for k in common:
                returned[k].append(i)

    without, best, pivot = {}, (0, 0), None
    for k, questions in dependencies.items():
        counts = Counter(records[i].label for i in returned[k])
        counts[original] += len(kept)
        without[k] = Withdrawal(tuple(questions), frozen(counts))
        total = sum(counts.values())
        rivals = total - counts[original]
        rank = Fraction(rivals, total), rivals
        if rank > best:
            best, pivot = rank, k
    indices = tuple(sorted(kept + returned[pivot])) if pivot is not None else ()
    return frozen(without), pivot, indices, tuple(records[i] for i in kept)


def challenge(pending, app, task, archive, facts, reader, limits, scope, *, preview=False):
    if not isinstance(limits, Limits) or scope not in ("without_one", "all", "auto"):
        raise ValueError("需要 Limits 和复查范围 without_one、all 或 auto")
    if pending is None:
        return Challenge(scope, "not_applicable")
    reference, report = pending
    if report.status != "reference_agreement":
        if scope != "auto":
            return Challenge(scope, "not_applicable")
        if 2*max(report.votes.values()) <= sum(report.votes.values()):
            return Challenge(scope, "no_majority")
        scope = "remaining"
    elif scope == "auto":
        scope = "without_one"
    original = report.majority
    steps = tuple((i, s) for i, s in enumerate(report.steps, 1) if s.response is not None)
    if not steps:
        return Challenge(scope, "no_observation" if scope == "remaining" else "no_rivals", original)
    if len(reference.records)*len(steps) > limits.search_limit:
        return Challenge(scope, "search_limit", original)
    if scope == "remaining":
        # Rivals are still present. Keep every prior answer in force.
        without, pivot = frozen({}), None
        indices = tuple(i for i, r in enumerate(reference.records)
                        if all(s.projection.read(r.fields) == s.response for _, s in steps))
        survivors = tuple(reference.records[i] for i in indices)
    else:
        without, pivot, indices, survivors = _withdraw(reference.records, steps, original)
    exclusions = tuple(_trace(steps, survivors, archive))

    def finish(status, step=None):
        return Challenge(scope, status, original, exclusions, without, pivot, step)

    if scope == "all":
        indices = tuple(range(len(reference.records)))
    elif scope == "without_one" and pivot is None:
        return finish("no_rivals")
    exclude = {k for s in report.steps for k in s.projection.inputs}
    choice, status = reference._choose(indices, app, archive, limits, exclude=exclude,
                                       original=original)
    if choice is None:
        return finish(status)
    projection, basis, gain = choice
    groups = _distribution((reference.records[i] for i in indices), projection)
    step, status = _read_step(app, task, archive, facts, reader, projection, basis, groups, gain,
                              preview=preview)
    if status == "known":
        votes = groups[step.response]
        margin = 2*votes[original] - sum(votes.values())
        status = "favours_original" if margin > 0 else "opposed" if margin < 0 else "tie"
    return finish(status, step)
