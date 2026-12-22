"""Jointly retain raw evidence for replaying a family of questions offline."""

from dataclasses import dataclass, field, replace
from typing import Mapping
from uuid import uuid4

from ..bindings import RuleLimit
from ..contracts import Exportable, Limits, Observation, Task, frozen, same
from ..engine import Lantern, _Execution
from .preservation import PremiseGap, Preservation, gaps, select_observations
from .reduction import minimum_union, observation_sets, proof_options


def _run(app, task, evidence, limits):
    # No facts, old conclusions, history, model or fallback reader. Missing
    # observations must remain unavailable, even for a competing route.
    policy = replace(limits, read_budget=0, review="all", capacity=None, loss=0)
    execution = _Execution(app, task, None, None, None, None, policy, evidence={},
                           archive=evidence)
    return execution.run(), execution.checks


def _confirmed(result):
    return tuple(a.goal for a in result.audit if a.disjoint)


@dataclass(frozen=True)
class Omission(Exportable):
    """Effects on the certified questions of withholding one raw observation."""
    axis: str
    status: str
    checks: int
    lost: tuple[str, ...] = ()
    unconfirmed: tuple[str, ...] = ()
    premise_gaps: tuple[PremiseGap, ...] = field(default=(), metadata={"optional": True})


@dataclass(frozen=True)
class Distillation:
    """Only a successful snapshot retains evidence. Reports omit private material."""

    status: str
    checks: int
    evaluated: int
    optimal: bool
    axes: tuple[str, ...] = ()
    omitted: tuple[str, ...] = ()
    cost: int = 0
    questions: tuple[Task, ...] = field(default=(), repr=False)
    confirmed: tuple[tuple[str, ...], ...] = ()
    _app: Lantern | None = field(default=None, repr=False)
    _evidence: Mapping[str, Observation] = field(default_factory=dict, repr=False)
    preservation: Preservation | None = None

    def to_dict(self):
        report = dict(status=self.status, checks=self.checks, evaluated=self.evaluated,
                      optimal=self.optimal, axes=list(self.axes), omitted=list(self.omitted),
                      cost=self.cost, questions=[list(t.goals) for t in self.questions],
                      confirmed=[list(group) for group in self.confirmed])
        if self.preservation is not None:
            report["preservation"] = self.preservation.to_dict()
        return report

    def replay(self, task, *, limits=Limits()):
        """Re-derive one certified question, including its exact confirmation policy."""
        if not isinstance(task, Task) or not isinstance(limits, Limits):
            raise TypeError("需要 Task 和 Limits")
        if self._app is None or task not in self.questions:
            raise ValueError("仅可复算这份记忆已核查的问题、对象和材料版本")
        result, _ = _run(self._app, task, self._evidence, limits)
        expected = self.confirmed[self.questions.index(task)]
        if set(expected).intersection(result.answers).difference(_confirmed(result)):
            return replace(result, status="needs_confirmation", answers=frozen({}),
                           memory=None, missing=task.goals)
        if result.status == "resolved" and gaps(self._app, result):
            return replace(result, status="needs_premise_check", answers=frozen({}),
                           memory=None, missing=task.goals)
        return result

    def without(self, axis, *, limits=Limits()):
        """Withhold a reading and check whether the value or its corroboration is lost."""
        if not isinstance(limits, Limits):
            raise TypeError("需要 Limits")
        if axis not in self.axes:
            raise ValueError("只能移除当前记忆实际保留的观察")
        subset = {k: v for k, v in self._evidence.items() if k != axis}
        lost, weaker, checks = {}, {}, 0
        missing_checks = []
        for task, confirmed in zip(self.questions, self.confirmed):
            result, spent = _run(self._app, task, subset,
                                 replace(limits, checks=limits.checks-checks))
            checks += spent
            if result.status not in ("resolved", "needs_confirmation", "needs_evidence",
                                      "no_candidate"):
                return Omission(axis, result.status, checks)
            missing_checks.extend(gaps(self._app, result))
            for audit in result.audit:
                if not any(p.status == "supported" for p in audit.paths):
                    lost[audit.goal] = None
                elif audit.goal in confirmed and not audit.disjoint:
                    weaker[audit.goal] = None
        return Omission(axis, "tested", checks, tuple(lost), tuple(g for g in weaker if g not in lost),
                        tuple(missing_checks))


def _pool(app, evidence, bound, enabled):
    """Recompile observed slots together, including ones from unselected branches."""
    domain = app.domain
    if domain is None:
        return app
    fields = dict(domain.fields)
    axes = list(app.axes.values())
    for (slot, _), axis in bound.items():
        if axis.key in evidence:
            fields[axis.key] = slot
            axes.append(axis)
    extra = tuple(op for op in domain.reserve if op.key in enabled)
    if not extra and len(axes) == len(app.axes):
        return app
    return Lantern.from_types(axes, fields, domain.operators+extra, domain.targets,
                              version=f"{app.version}~{uuid4().hex}", depth=domain.depth,
                              max_rules=domain.max_rules)


def distill(app, scope, archive, bound, enabled, confirmed, questions, max_axes, limits):
    if not isinstance(limits, Limits) or any(not isinstance(t, Task) for t in questions):
        raise TypeError("需要 Task 和 Limits")
    if max_axes is not None and (type(max_axes) is not int or max_axes < 0):
        raise ValueError("保留的观察维度上限必须是非负整数")
    if not questions or scope is None:
        return Distillation("empty", 0, 0, False)
    tasks = []
    for task in questions:
        if (app.version, task.subject, task.revision) != scope:
            raise ValueError("只能精简同一领域版本、对象和材料修订号的问题")
        if task not in tasks:
            tasks.append(task)

    evidence = {k: obs for k, obs in archive.items() if obs.status == "known"}
    try:
        domain = _pool(app, archive, bound, enabled)
    except RuleLimit:
        return Distillation("rule_limit", 0, 0, False)

    checks = 0
    groups, originals = {}, []
    exact = True
    for task in tasks:
        # An unknown reading is useful for explaining a gap but can never
        # enter the retained observations or support a proof.
        available = archive if task.preserve else evidence
        result, spent = _run(domain, task, available, replace(limits, checks=limits.checks-checks))
        checks += spent
        if result.status != "resolved":
            return Distillation(result.status, checks, 0, False)
        if confirmed.intersection(task.goals).difference(_confirmed(result)):
            return Distillation("needs_confirmation", checks, 0, False)
        originals.append(result)
        for audit in result.audit:
            proofs, complete = proof_options(audit, limits.route_limit, task.origins)
            exact &= complete
            # Distinct formulas with identical observation sets share a state.
            # All of them will run again on the retained subset.
            choices = observation_sets(proofs)
            groups.setdefault(frozenset(choices), choices)

    order = {k: i for i, k in enumerate(domain.axes)}

    def rank(keys):
        return len(keys), sum(domain.axes[k].cost for k in keys), tuple(sorted(order[k] for k in keys))

    chosen, work, complete = minimum_union(tuple(groups.values()), rank, limits.search_limit)
    exact &= complete
    preservation = None
    if any(t.preserve for t in tasks):
        preservation = select_observations(domain, originals, chosen, exact, limits.search_limit)
        work, exact = preservation.evaluated, preservation.optimal
        if preservation.gaps:
            return Distillation("needs_premise_check", checks, work, False, preservation=preservation)
        chosen = frozenset(preservation.axes)
    if max_axes is not None and len(chosen) > max_axes:
        return Distillation("capacity" if exact else "search_limit", checks, work, exact,
                            preservation=preservation)

    retained = frozen({k: evidence[k] for k in domain.axes if k in chosen})
    for task, original in zip(tasks, originals):
        replay, spent = _run(domain, task, retained, replace(limits, checks=limits.checks-checks))
        checks += spent
        if replay.status != "resolved":
            return Distillation(replay.status, checks, work, False)
        if (any(not same(replay.answers[g], original.answers[g]) for g in task.goals)
                or not set(_confirmed(original)).issubset(_confirmed(replay))
                or gaps(domain, replay)):
            return Distillation("replay_failed", checks, work, False)

    return Distillation("ready", checks, work, exact, tuple(retained),
                        tuple(k for k in evidence if k not in chosen),
                        sum(domain.axes[k].cost for k in chosen), tuple(tasks),
                        tuple(map(_confirmed, originals)), domain, retained, preservation)
