"""Local full reviews. Never share hypothetical cases between projections."""

from __future__ import annotations

from dataclasses import dataclass

from ..contracts import Observation, Route, same, scalar_key, source_roots
from ..retention import check


@dataclass(frozen=True)
class CaseReview:
    """A hypothetical verdict, never an observation, claim or scheduling decision."""
    status: str
    changed: bool = False
    conflict: tuple[str, ...] = ()
    possible: tuple[str, ...] = ()
    supported: frozenset[Route] = frozenset()
    contrary: frozenset[str] = frozenset()
    direct: frozenset[str] = frozenset()

    def certificates(self, paths):
        # A joint path can now need fewer readings than the first time we saw it.
        # The caller excludes competing inputs before relying on the last rule.
        return tuple(frozenset(p.missing) for p in paths
                     if p.status == "pending" and p.missing
                     and (p.route.rules[-1] in self.contrary if p.route.rules else p.route.goal in self.direct))


def _assignment(values):
    return tuple((key, scalar_key(values[key])) for key in sorted(values))


class ReplayTable:
    """Bound to a single guard's fixed task, reference engine, facts and limits."""

    def __init__(self, plan):
        self.plan = plan
        self.scope = None
        self.rows = {}

    def bind(self, rules, answers, sources):
        # Live sources are never inferred from a simulated reader. If a planned
        # original changes, start afresh even when its recorded value matches.
        changed = ()
        if self.plan is not None:
            expected, roots = self.plan.sources, self.plan.origins
            changed = tuple((k, source_roots((v,), roots)) for k, v in sorted(sources.items())
                            if k in expected and source_roots((v,), roots) != source_roots((expected[k],), roots))
        scope = tuple(rule.key for rule in rules), _assignment(answers), changed
        if scope != self.scope:
            self.rows.clear()
            self.scope = scope

    def fits(self, count, remaining, completions):
        if count <= remaining:
            return True
        # Reject huge products before enumerating. A partial hit cannot prove stability.
        if count > remaining + len(self.rows):
            return False
        return sum(_assignment(world) not in self.rows for _, world in completions()) <= remaining

    def get(self, world):
        return self.rows.get(_assignment(world))

    def remember(self, world, case):
        if case.status in ("resolved", "conflict") and not case.possible:
            self.rows[_assignment(world)] = case


def _joint_conflict(rules, readings, answers):
    """Conservative closure independent of which pending branch is read first."""
    values = dict(readings)
    remaining = rules
    while remaining:
        deferred = []
        for rule in remaining:
            if not values.keys() >= set(rule.inputs):
                deferred.append(rule)
                continue
            status, value = check(rule, values)
            if status != "accepted":
                continue
            key = rule.output
            if key in values and not same(values[key], value):
                return (key,)
            values[key] = value
        if len(deferred) == len(remaining):
            break
        remaining = deferred
    return tuple(k for k, v in answers.items() if k not in values or not same(values[k], v))


def review_case(app, task, facts, limits, rules, answers, world):
    def read(_task, axis):
        value = world.get(axis.key)
        if value is None:
            return Observation("unknown")
        return Observation("known", value, axis.key)

    result = app.run(task, facts, reader=read, limits=limits)
    if result.status not in ("resolved", "conflict"):
        return CaseReview(result.status)
    possible = ()
    if result.status == "resolved":
        # A missing parent can hide a competing producer in the reference order.
        readings = {k: v for k, v in world.items() if v is not None}
        possible = _joint_conflict(rules, readings, answers)
    changed = (result.status == "conflict" or result.answers.keys() != answers.keys()
               or any(not same(result.answers[k], v) for k, v in answers.items()))
    supported = frozenset(p.route for audit in result.audit for p in audit.paths if p.status == "supported")
    contrary = frozenset(r.proposal.rule for c in result.cycles for r in c.reviews
                         if r.status == "accepted" and r.output in answers
                         and not same(r.candidate, answers[r.output]))
    direct = frozenset(k for c in result.cycles for k, obs in c.observed.items()
                       if k in answers and obs.status == "known" and not same(obs.value, answers[k]))
    return CaseReview(result.status, changed, result.conflict, possible, supported, contrary, direct)
