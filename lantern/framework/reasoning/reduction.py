"""Reversible selection and folding of fully audited, task-specific proofs."""

from collections import defaultdict
from dataclasses import dataclass, field, replace
from itertools import combinations, islice, product
from math import prod
from uuid import uuid4

from ..contracts import Exportable, GoalAudit, Limits, Memory, Result, Route, Step, Task, same, source_roots
from ..engine import Lantern, _Execution
from .premises import diagnose, unknown_observations
from .preservation import Preservation, gaps, select_observations
from ..retention import _Chain


@dataclass(frozen=True)
class Block:
    inputs: tuple[str, ...]
    output: str
    steps: tuple[Step, ...]


@dataclass(frozen=True)
class Structure(Exportable):
    original_version: str
    version: str
    task: Task
    axes: tuple[str, ...]
    dormant_axes: tuple[str, ...]
    dormant_rules: tuple[str, ...]
    folded: tuple[str, ...]
    blocks: tuple[Block, ...]
    routes: tuple[Route, ...]
    confirmed: tuple[str, ...]
    cost: int
    evaluated: int
    optimal: bool


@dataclass(frozen=True)
class Reduction:
    """The source remains authoritative. No reduced graph escapes its task boundary."""
    status: str
    plan: Structure | None
    result: Result | None
    spent: int
    checks: int
    _source: Lantern
    _active: Lantern
    _alternatives: tuple[Route, ...] = ()
    restore_checks: int = 0
    _full_audit: tuple[GoalAudit, ...] = field(default=(), repr=False, compare=False)
    _unknown: tuple[str, ...] = field(default=(), repr=False, compare=False)
    preservation: Preservation | None = None

    def diagnose(self, premise, *, origins=None):
        """Compare the full review to the actual audited replay, including folded steps."""
        if self.plan is None or self.result is None:
            raise ValueError("需要已复算通过的精简方案")
        unknown = self._unknown if self._full_audit else unknown_observations(self.result)
        return diagnose(self._source, self.plan.task, self._full_audit or self.result.audit,
                        premise, origins, unknown, compact=(self._active, self.result),
                        dormant=self.plan.dormant_axes)

    def restore(self):
        """Recover the exact original domain, including unbound operations."""
        return self._source

    def to_dict(self):
        report = {"status": self.status, "spent": self.spent, "checks": self.checks,
                  "restore_checks": self.restore_checks,
                  "plan": self.plan.to_dict() if self.plan is not None else None}
        if self.preservation is not None:
            report["preservation"] = self.preservation.to_dict()
        return report

    def reopen(self, task, memory):
        if not isinstance(memory, Memory):
            raise ValueError("需要有效摘要")
        if memory.version == self._source.version:
            return self._source.reopen(task, memory)
        if self.plan is None or task != self.plan.task:
            raise ValueError("精简摘要只能用于原任务和原材料版本")
        return self._active.reopen(task, memory)

    def run(self, task, facts=None, *, reader=None, proposer=None, limits=Limits()):
        """Reopen for changed questions, new evidence or a full competitive review."""
        if not isinstance(task, Task) or not isinstance(limits, Limits):
            raise TypeError("需要 Task 和 Limits")
        facts = {} if facts is None else dict(facts)
        full = (self._active is self._source or task != self.plan.task or proposer is not None
                or not self._active.axes.keys() >= facts.keys())
        if not full and self._alternatives:
            # A parked rule using only the retained observations could now
            # disagree. It must never be hidden by an available-only review.
            available = (set(self._active.axes) if reader is not None else
                         {k for k, v in facts.items() if v is not None})
            full = ((reader is not None and limits.review == "all")
                    or any(available.issuperset(r.observations) for r in self._alternatives))
        if full:
            return self._source.run(task, facts, reader=reader, proposer=proposer, limits=limits)

        evidence = {}
        execution = _Execution(self._active, task, facts, reader, None, None, limits, evidence=evidence)
        result = execution.run()
        if (not self._alternatives or result.status not in
                ("needs_evidence", "needs_confirmation", "no_candidate")):
            return result
        # A failed short route can still have a working alternative. Reuse
        # original readings only, and charge both attempts against one budget.
        budget = None if limits.read_budget is None else limits.read_budget-result.spent
        remaining = replace(limits, read_budget=budget, checks=limits.checks-execution.checks)
        retried = _Execution(self._source, task, facts, reader, None, None, remaining,
                             evidence=evidence).run()
        return replace(retried, spent=result.spent+retried.spent)


def proof_options(audit, limit, origins):
    """All supported proofs, retaining independent corroboration when present."""
    paths = [p for p in audit.paths if p.status == "supported" and not p.route.seeds]
    if not audit.disjoint:
        return [(p.route,) for p in paths], True
    # Preserve even optional corroboration. Start with the known witness so
    # a small comparison budget can never demote this goal to one path.
    first = tuple(audit.paths[i].route for i in audit.disjoint)
    pairs = {first: None}
    roots = {p.sources: source_roots(p.sources, origins) for p in paths}
    for i, (a, b) in enumerate(combinations(paths, 2)):
        if i >= limit:
            return list(pairs), False
        if roots[a.sources].isdisjoint(roots[b.sources]):
            pairs[(a.route, b.route)] = None
    return list(pairs), True


def proof_inputs(proof):
    return frozenset(k for r in proof for k in r.observations)


def observation_sets(proofs):
    """Keep each proof (including both witnesses of a pair) as one choice."""
    return tuple(dict.fromkeys(map(proof_inputs, proofs)))


def minimum_union(groups, rank, limit):
    """Choose one set per group. Rank by cardinality first, then caller tie breaks."""
    # This feasible fallback can be verified even if the search is interrupted.
    best = frozenset().union(*(min(group, key=rank) for group in groups))
    states = {frozenset(): None}
    work = 0
    for index, group in enumerate(groups):
        following = {}
        for chosen in states:
            for option in group:
                if work >= limit:
                    return best, work, False
                work += 1
                union = chosen | option
                if len(union) > len(best) or union in following:
                    continue
                following[union] = None
                if index == len(groups)-1 and rank(union) < rank(best):
                    best = union
        states = following
    return best, work, True


def select_proofs(app, result, limits):
    """Select jointly for answered goals, using the same metric as final replay."""
    groups, complete = [], True
    for audit in result.audit:
        if audit.goal not in result.answers:
            continue
        options, exact = proof_options(audit, limits.route_limit, result.task.origins)
        if not options:
            raise ValueError("精简需要每个目标的本次原始证据")
        groups.append(options)
        complete &= exact
    total = prod(map(len, groups))
    count = min(total, limits.search_limit)
    goals = set(result.task.goals)

    def rank(batch):
        axes = {k for proof in batch for r in proof for k in r.observations}
        rules = {k for proof in batch for r in proof for k in r.rules}
        middle = {app.rules[k].output for k in rules} - goals - axes
        return len(axes), sum(app.axes[k].cost for k in axes), len(middle), len(rules)

    best = min(islice(product(*groups), count), key=rank)
    routes = tuple(r for proof in best for r in proof)
    return routes, count, complete and count == total


@dataclass(frozen=True)
class ProofChoice:
    routes: tuple[Route, ...]
    evaluated: int
    optimal: bool
    preservation: Preservation | None = None


def choose_proofs(app, result, limits):
    routes, count, optimal = select_proofs(app, result, limits)
    if not result.task.preserve:
        return ProofChoice(routes, count, optimal)
    comparison = select_observations(app, (result,), proof_inputs(routes), optimal, limits.search_limit)
    if comparison.gaps:
        return ProofChoice((), comparison.evaluated, False, comparison)
    keys = frozenset(comparison.axes)
    # Keep every supported route over these inputs. A third method can be
    # essential to another premise even when it contributes no new value.
    routes = tuple(p.route for a in result.audit if a.goal in result.answers for p in a.paths
                   if p.status == "supported" and not p.route.seeds
                   and keys.issuperset(p.route.observations))
    return ProofChoice(routes, comparison.evaluated, comparison.optimal, comparison)


def _fold(app, task, axes, rules):
    producers, consumers = defaultdict(list), defaultdict(list)
    protected = set(axes).union(task.goals)
    for goal in task.confirm:
        protected.update(app._aliases.get(goal, ()))
    for rule in rules:
        producers[rule.output].append(rule)
        for key in rule.inputs:
            consumers[key].append(rule)
    private = {k: rs[0] for k, rs in producers.items()
               if k not in protected and len(rs) == len(consumers[k]) == 1}
    executable, blocks = [], []
    for root in rules:
        if root.output in private:
            continue
        inputs, steps = {}, []

        def collect(rule):
            for k in rule.inputs:
                if k in private:
                    collect(private[k])
                else:
                    inputs[k] = None
            steps.append(rule)

        collect(root)
        blocks.append(Block(tuple(inputs), root.output, tuple(Step.from_rule(r) for r in steps)))
        if len(steps) == 1:
            executable.append(root)
        else:
            executable.append(_Chain(root.key, tuple(inputs), root.output, root.question,
                                     root.principle, root.derive, root.verify, root.applies,
                                     expression=root.expression, operator=root.operator,
                                     field=root.field, stages=tuple(steps)))
    return tuple(executable), tuple(blocks), tuple(private)


def simplify(app, task, facts, reader, proposer, limits):
    if not isinstance(task, Task) or not isinstance(limits, Limits):
        raise TypeError("需要 Task 和 Limits")
    evidence = {}
    limits = replace(limits, review="all")
    baseline = _Execution(app, task, facts, reader, proposer, None, limits, evidence=evidence)
    original = baseline.run()
    if original.status != "resolved":
        return Reduction(original.status, None, original, original.spent, baseline.checks, app, app,
                         restore_checks=baseline.restore_checks)
    remaining = replace(limits, checks=limits.checks-baseline.checks)
    reduction = reduce_verified(app, original, evidence, remaining)
    return replace(reduction, spent=original.spent, checks=baseline.checks+reduction.checks,
                   restore_checks=baseline.restore_checks+reduction.restore_checks)


def reduce_verified(app, original, evidence, limits, choice=None):
    """Use the private observation store of a completed full review in this call."""
    task = original.task
    choice = choice or choose_proofs(app, original, limits)
    preservation = choice.preservation
    if preservation is not None and preservation.gaps:
        return Reduction("needs_premise_check", None, original, 0, 0, app, app,
                         preservation=preservation)
    routes = choice.routes
    needed_axes = proof_inputs(routes)
    needed_rules = {k for r in routes for k in r.rules}
    axes = {k: a for k, a in app.axes.items() if k in needed_axes}
    rules = tuple(r for k, r in app.rules.items() if k in needed_rules)
    dormant_axes = tuple(k for k in app.axes if k not in needed_axes)
    dormant_rules = tuple(k for k in app.rules if k not in needed_rules)
    active_rules, blocks, folded = _fold(app, task, axes, rules)
    confirmed = tuple(a.goal for a in original.audit if a.disjoint)
    active = app
    if folded or dormant_axes or dormant_rules:
        active = Lantern(axes.values(), active_rules, version=f"{app.version}~{uuid4().hex}")
        # A dormant route can define the link between a goal and its alias.
        active._aliases = app._aliases
    structure = Structure(app.version, active.version, task, tuple(axes), dormant_axes,
                          dormant_rules, folded, blocks, routes, confirmed,
                          sum(a.cost for a in axes.values()), choice.evaluated, choice.optimal)
    if active is app and preservation is None:
        return Reduction("unchanged", structure, original, 0, 0, app, app)

    # No model, previous answers, summary or audit log participates in the replay.
    remaining = replace(limits, read_budget=0)
    replay = _Execution(active, task, None, None, None, None, remaining,
                        evidence={k: evidence[k] for k in axes})
    compact = replay.run()
    checks = replay.checks
    if compact.status != "resolved":
        return Reduction(compact.status, None, None, 0, checks, app, app,
                         restore_checks=replay.restore_checks)
    if (any(not same(original.answers[g], compact.answers[g]) for g in task.goals)
            or any(a.goal in confirmed and not a.disjoint for a in compact.audit)
            or gaps(active, compact)):
        return Reduction("replay_failed", None, None, 0, checks, app, app,
                         restore_checks=replay.restore_checks)
    alternatives = tuple(p.route for audit in original.audit for p in audit.paths
                         if not needed_axes.issuperset(p.route.observations)
                         or not needed_rules.issuperset(p.route.rules))
    return Reduction("unchanged" if active is app else "reduced",
                     structure, compact, 0, checks, app, active, alternatives,
                     restore_checks=replay.restore_checks, _full_audit=original.audit,
                     _unknown=unknown_observations(original), preservation=preservation)
