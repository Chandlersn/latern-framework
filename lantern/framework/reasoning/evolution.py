"""Bounded, task-local trials of grounded extensions on a fixed body of evidence."""

from dataclasses import dataclass, replace
from uuid import uuid4

from ...core import Axis
from ..bindings import RuleLimit
from ..contracts import Comparison, Focus, FollowUp, Limits, Result, Task, Trial, same
from ..engine import Lantern, _Execution, _TrialChecks
from .followup import capture, premise_questions, recommend
from .joint import compare, group_changes
from .preservation import gaps
from .reduction import Reduction, choose_proofs, reduce_verified


@dataclass(frozen=True)
class Evolution:
    """Only the retained domain and its own result can be used for the next task."""
    app: Lantern
    result: Result | None
    stop: str
    history: tuple[Trial, ...]
    reduction: Reduction | None = None
    comparison: Comparison | None = None
    follow_up: FollowUp | None = None
    focus: Focus | None = None

    @property
    def spent(self):
        return sum(t.spent for t in self.history)

    @property
    def checks(self):
        return sum(t.checks for t in self.history) + (self.reduction.checks if self.reduction else 0)

    @property
    def reused_checks(self):
        return sum(t.reused_checks for t in self.history)

    @property
    def restore_checks(self):
        extra = self.reduction.restore_checks if self.reduction else 0
        return sum(t.restore_checks for t in self.history) + extra

    @property
    def total_checks(self):
        return self.checks + self.restore_checks

    @property
    def preservation(self):
        return self.reduction.preservation if self.reduction is not None else None

    def diagnose(self, premise, *, origins=None):
        """Inspect the selected version, comparing its reduction when available."""
        if self.reduction is not None and self.reduction.plan is not None:
            return self.reduction.diagnose(premise, origins=origins)
        return self.app.diagnose(self.result, premise, origins=origins)

    def to_dict(self):
        """Export decisions separately from potentially sensitive source material."""
        report = {"version": self.app.version, "stop": self.stop, "spent": self.spent,
                  "checks": self.checks, "reused_checks": self.reused_checks,
                  "restore_checks": self.restore_checks, "total_checks": self.total_checks,
                  "history": [t.to_dict() for t in self.history]}
        if self.reduction is not None:
            report["reduction"] = self.reduction.to_dict()
        if self.comparison is not None:
            report["comparison"] = self.comparison.to_dict()
        if self.follow_up is not None:
            report["follow_up"] = self.follow_up.to_dict()
        if self.focus is not None:
            report["focus"] = self.focus.to_dict()
        return report


class _Bindings:
    """Temporary ask_N labels can change after each accepted extension."""

    def __init__(self, app, bind):
        self.bind = bind
        self.taken = set(app.dimensions)
        self.bound = {}

    def axis(self, request):
        identity = request.field, request.ordinal
        if identity not in self.bound:
            if self.bind is None:
                key = request.key
                i = 1
                while key in self.taken:
                    key = f"ask_{i}"
                    i += 1
                axis = Axis(key, request.question)
            else:
                axis = self.bind(request)
            if not isinstance(axis, Axis) or axis.key in self.taken:
                raise ValueError("不同的新增观察项必须绑定到不同且未占用的 Axis 名称")
            self.taken.add(axis.key)
            self.bound[identity] = axis
        return self.bound[identity]

    def unavailable(self, hypothesis, evidence):
        # Resolve hypothetical labels to their actual bindings. A later report
        # may use ask_1 for an entirely different field.
        aliases = {q.key: self.bound.get((q.field, q.ordinal)) for q in hypothesis.requests}
        for route in hypothesis.routes:
            for key in route.observations:
                if key in aliases:
                    if aliases[key] is None:
                        continue
                    key = aliases[key].key
                if key in evidence and evidence[key].status == "unknown":
                    return True
        return False

    def unknown(self, request, evidence):
        axis = self.bound.get((request.field, request.ordinal))
        return axis is not None and axis.key in evidence and evidence[axis.key].status == "unknown"


def _recoverable(app, result):
    if result.memory is None:
        return set()
    return set(result.memory.values).union(app.rules[k].output for k in result.memory.recipes)


def _route_key(route, rules, aliases):
    """Scheduling hint independent of temporary slot and version names."""
    return (tuple(aliases.get(k, k) for k in route.observations),
            tuple(rules[k].operator or k for k in route.rules))


def _decision(old, previous, new, result, gained, lost, added, activate, alternatives):
    if result.status in ("conflict", "outside"):
        return result.status
    if result.status not in ("resolved", "needs_evidence", "needs_confirmation", "no_candidate"):
        return "incomplete"
    if any(not same(previous.answers[k], result.answers[k])
           for k in previous.answers.keys() & result.answers.keys()):
        return "conflict"
    if lost:
        return "lost_answer"
    if not gained and not (alternatives and result.answers):
        return "no_gain"
    protected = set(result.task.protected) & _recoverable(old, previous)
    if not protected.issubset(_recoverable(new, result)):
        return "lost_protected"

    if alternatives:
        confirmed = {a.goal for a in previous.audit if a.disjoint}
        if confirmed.difference(a.goal for a in result.audit if a.disjoint):
            return "lost_confirmation"
    # A coincidental improvement elsewhere cannot justify idle additions.
    goals = result.answers if alternatives else gained
    support = [p.route for a in result.audit if a.goal in goals
               for p in a.paths if p.status == "supported"]
    used = {k for r in support for k in r.observations}
    methods = {new.rules[k].operator for r in support for k in r.rules}
    if not used.issuperset(added) or not methods.issuperset(activate):
        return "unused"
    return "accepted"


class _Trials:
    """One shared observation store and one budget across all versions."""

    def __init__(self, app, task, facts, reader, proposer, bind, limits, max_trials, max_new_axes,
                 simplify, alternatives):
        self.root, self.task = app, task
        self.facts = {} if facts is None else dict(facts)
        self.reader, self.proposer = reader, proposer
        self.bindings = _Bindings(app, bind)
        self.remaining = limits
        self.max_trials, self.max_new_axes = max_trials, max_new_axes
        self.simplify = simplify
        self.alternatives = alternatives
        self.evidence, self.history, self.branches = {}, [], []
        self.premise_branches = []
        self.trial_checks = _TrialChecks(app.domain) if app.domain is not None else None
        self.archive = {}
        self.supports = {}

    def preference(self, hypotheses):
        """Prefer earlier proofs of this goal, then inputs known from any goal."""
        if not self.archive:
            return ()
        aliases, cost = {}, 0
        for q in hypotheses[0].requests:
            axis = self.bindings.bound.get((q.field, q.ordinal))
            if axis and axis.key in self.archive and self.archive[axis.key].status == "known":
                aliases[q.key] = axis.key
                cost += axis.cost
        new = len(hypotheses[0].requests) - len(aliases)
        matched = set()
        if not new:
            for h in hypotheses:
                known = self.supports.get(h.goal)
                steps = {s.rule: s for s in h.steps}
                if known and all(_route_key(r, steps, aliases) in known for r in h.routes):
                    matched.add(h.goal)
        return -len(matched), new, cost if not new else 0

    def limit(self, requests):
        if len(self.history)-1 >= self.max_trials:
            return "trial_limit"
        if not self.remaining.checks:
            # An entirely local comparison can still be free. Never bind a
            # fresh field or invoke a proposer speculatively at this point.
            if (not self.trial_checks or not self.trial_checks.entries or self.proposer is not None
                    or any((q.field, q.ordinal) not in self.bindings.bound for q in requests)):
                return "check_limit"
        return None

    def run(self, candidate, parent=None, previous=None, hypotheses=(), added=()):
        execution = _Execution(candidate, self.task, self.facts, self.reader, self.proposer,
                               None, self.remaining, evidence=self.evidence, archive=self.archive,
                               trial_checks=self.trial_checks)
        # A reserve operator can depend on an original but unread axis. The
        # compiled plan exposes those dependencies without invoking a reader.
        if (previous is not None and not self.remaining.checks
                and any(a.key not in self.evidence for a in execution.plan.observations)):
            result = execution.result("check_limit")
        else:
            result = execution.run()
        budget = self.remaining.read_budget
        self.remaining = replace(self.remaining, checks=self.remaining.checks-execution.checks,
                                 read_budget=None if budget is None else budget-result.spent)
        prior = previous.answers if previous is not None else {}
        gained = tuple(k for k in result.answers if k not in prior)
        lost = tuple(k for k in prior if k not in result.answers)
        activate = {k for h in hypotheses for k in h.activate}
        decision = ("baseline" if previous is None else
                    _decision(parent, previous, candidate, result, gained, lost, added, activate,
                              self.alternatives))
        if (decision in ("baseline", "accepted", "no_gain") and
                result.status in ("needs_evidence", "needs_confirmation", "no_candidate")):
            branch = capture(len(self.history), result)
            if branch is not None:
                self.branches.append(branch)
        if self.task.preserve and result.status == "resolved" and decision in ("unused", "no_gain"):
            # An attempted extension can fail solely because a potential
            # witness had no reading. Keep its questions, never its answers.
            self.premise_branches.append((len(self.history), gaps(candidate, result)))
        score = sum(self.task.weights[k] for k in result.answers)
        self.history.append(Trial(candidate.version, parent.version if parent else None,
                                  hypotheses[0] if hypotheses else None, added, result.status,
                                  decision, gained, lost, score, result.spent, execution.checks,
                                  tuple(execution.reused), result.conflict, hypotheses[1:],
                                  reused_checks=execution.reused_checks,
                                  restore_checks=execution.restore_checks))
        return result

    def attempt(self, parent, previous, report, indices):
        batch = tuple(report.hypotheses[i] for i in indices)
        axes = {q.key: self.bindings.axis(q) for h in batch for q in h.requests}
        added = tuple(a.key for a in axes.values())
        version = f"{self.root.version}~{uuid4().hex}"
        try:
            new = parent.expand(report, version=version, selected=indices, axes=axes)
        except RuleLimit:
            # Recompilation can expose extra paths for goals outside this task.
            self.history.append(Trial(version, parent.version, batch[0], added, "rule_limit",
                                      "incomplete", (), (), 0, 0, 0, (), (), batch[1:]))
            return None, None
        return new, self.run(new, parent, previous, batch, added)

    def unmet(self, original, blocked, comparison, reason):
        """Keep the root review, without adopting an ineligible alternative."""
        report = blocked.choice.preservation
        follow_up = premise_questions(self.history, blocked.point.trial, report.gaps)
        if follow_up is None:
            wanted = {(g.goal, g.premise, g.kind) for g in report.gaps}
            for trial, branch in self.premise_branches:
                relevant = (g for g in branch if (g.goal, g.premise, g.kind) in wanted)
                lead = premise_questions(self.history, trial, relevant)
                if lead and (follow_up is None or lead.cost < follow_up.cost):
                    follow_up = lead
        rejected = Reduction("needs_premise_check", None, None, 0, 0,
                             self.root, self.root, preservation=report)
        return Evolution(self.root, original, reason, tuple(self.history),
                         rejected, comparison, follow_up)

    def finish(self, current, result, reason, comparison=None, choice=None):
        if reason in ("conflict", "outside"):
            return Evolution(self.root, None, reason, tuple(self.history), comparison=comparison)
        reduction = None
        if comparison is None and reason == "needs_confirmation" and self.task.preserve:
            # Greedy search has no comparison frontier to report premise gaps.
            report = choose_proofs(current, result, self.remaining).preservation
            if any(gap.goal in result.missing for gap in report.gaps):
                trial = next(i for i, t in enumerate(self.history) if t.version == current.version)
                rejected = Reduction("needs_premise_check", None, None, 0, 0,
                                     current, current, preservation=report)
                return Evolution(current, result, rejected.status, tuple(self.history), rejected,
                                 follow_up=premise_questions(self.history, trial, report.gaps))
        if self.simplify and reason == "resolved":
            reduction = reduce_verified(current, result, self.evidence, self.remaining, choice)
            if reduction.status == "needs_premise_check":
                trial = next(i for i, t in enumerate(self.history) if t.version == current.version)
                follow_up = premise_questions(self.history, trial, reduction.preservation.gaps)
                return Evolution(current, result, reduction.status, tuple(self.history),
                                 reduction, comparison, follow_up)
            if (reduction.status in ("conflict", "outside", "replay_failed")
                    or ((self.alternatives or self.task.preserve) and reduction.plan is None)):
                if comparison is not None:
                    comparison = replace(comparison, status=reduction.status, optimal=False,
                                         selected=None, frontier=())
                return Evolution(self.root, None, reduction.status, tuple(self.history),
                                 reduction, comparison)
        # A failed replay must not leave any step of the proposed path adopted.
        if comparison is not None:
            for index in comparison.selected_path:
                self.history[index] = replace(self.history[index], decision="accepted")
        follow_up = None
        if self.branches and result.missing and reason != "within_loss":
            follow_up = recommend(self, current, result)
        return Evolution(current, result, reason, tuple(self.history), reduction, comparison, follow_up)


def _greedy(trials, result):
    current = trials.root
    while result.status in ("needs_evidence", "needs_confirmation", "no_candidate"):
        report = current.reflect(trials.task, result, limits=trials.remaining)
        if not report.complete:
            return trials.finish(current, result, report.findings[0].reason)
        choices = group_changes(report, result.missing, trials.preference)
        if not choices:
            break
        stop = "no_gain"
        for group in choices:
            i = next((j for j in group
                      if not trials.bindings.unavailable(report.hypotheses[j], trials.evidence)), None)
            if i is None:
                continue
            count = len(current.axes) - len(trials.root.axes) + len(report.hypotheses[i].requests)
            if trials.max_new_axes is not None and count > trials.max_new_axes:
                if stop == "no_gain":
                    stop = "axis_limit"
                continue
            limit = trials.limit(report.hypotheses[i].requests)
            if limit:
                return trials.finish(current, result, limit)
            new, attempt = trials.attempt(current, result, report, (i,))
            last = trials.history[-1]
            if last.decision in ("conflict", "outside"):
                return trials.finish(current, result, last.decision)
            if last.decision == "incomplete":
                stop = last.status
            if last.decision == "accepted":
                current, result = new, attempt
                break
        else:
            return trials.finish(current, result, stop)
    return trials.finish(current, result, result.status)


def _prepare(app, task, facts, reader, proposer, bind, limits, max_trials, max_new_axes, simplify,
             strategy, answer_loss):
    if not isinstance(task, Task) or not isinstance(limits, Limits):
        raise TypeError("需要 Task 和 Limits")
    if type(max_trials) is not int or max_trials < 0 or (max_new_axes is not None and
            (type(max_new_axes) is not int or max_new_axes < 0)):
        raise ValueError("试用次数和新增观察上限必须是非负整数")
    if bind is not None and not callable(bind):
        raise TypeError("bind 需要把新增观察项绑定到 Axis")
    if type(simplify) is not bool:
        raise TypeError("simplify 应为布尔值")
    if strategy not in ("greedy", "joint", "adaptive", "minimal"):
        raise ValueError("试用策略应为 greedy、joint、adaptive 或 minimal")
    if type(answer_loss) is not int or answer_loss < 0 or (answer_loss and strategy == "greedy"):
        raise ValueError("允许的答案权重损失必须是非负整数，greedy 只接受零损失")
    simplify = simplify or bool(task.preserve)
    if simplify or strategy != "greedy":
        limits = replace(limits, review="all")
    return _Trials(app, task, facts, reader, proposer, bind, limits, max_trials, max_new_axes,
                   simplify or strategy == "minimal", strategy == "minimal")


def _search(trials, strategy, answer_loss):
    initial = trials.run(trials.root)
    if strategy != "greedy":
        return compare(trials, initial, answer_loss, strategy)
    return _greedy(trials, initial)


def evolve(app, task, facts, reader, proposer, bind, limits, max_trials, max_new_axes, simplify,
           strategy, answer_loss):
    trials = _prepare(app, task, facts, reader, proposer, bind, limits, max_trials, max_new_axes,
                      simplify, strategy, answer_loss)
    return _search(trials, strategy, answer_loss)
