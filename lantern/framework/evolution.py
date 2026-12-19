"""Bounded, task-local trials of grounded extensions on a fixed body of evidence."""

from dataclasses import dataclass, replace
from uuid import uuid4

from ..core import Axis
from .bindings import RuleLimit
from .contracts import Comparison, Limits, Result, Task, Trial, same
from .engine import Lantern, _Execution
from .joint import compare, group_changes
from .reduction import Reduction, reduce_verified


@dataclass(frozen=True)
class Evolution:
    """Only the retained domain and its own result can be used for the next task."""
    app: Lantern
    result: Result | None
    stop: str
    history: tuple[Trial, ...]
    reduction: Reduction | None = None
    comparison: Comparison | None = None

    @property
    def spent(self):
        return sum(t.spent for t in self.history)

    @property
    def checks(self):
        return sum(t.checks for t in self.history) + (self.reduction.checks if self.reduction else 0)

    def to_dict(self):
        """Export decisions separately from potentially sensitive source material."""
        report = {"version": self.app.version, "stop": self.stop, "spent": self.spent,
                  "checks": self.checks, "history": [t.to_dict() for t in self.history]}
        if self.reduction is not None:
            report["reduction"] = self.reduction.to_dict()
        if self.comparison is not None:
            report["comparison"] = self.comparison.to_dict()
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


def _decision(old, previous, new, result, gained, lost, added, activate):
    if result.status in ("conflict", "outside"):
        return result.status
    if result.status not in ("resolved", "needs_evidence", "needs_confirmation", "no_candidate"):
        return "incomplete"
    if any(not same(previous.answers[k], result.answers[k])
           for k in previous.answers.keys() & result.answers.keys()):
        return "conflict"
    if lost:
        return "lost_answer"
    if not gained:
        return "no_gain"
    protected = set(result.task.protected) & _recoverable(old, previous)
    if not protected.issubset(_recoverable(new, result)):
        return "lost_protected"

    # A coincidental improvement elsewhere cannot justify idle additions.
    support = [p.route for a in result.audit if a.goal in gained
               for p in a.paths if p.status == "supported"]
    used = {k for r in support for k in r.observations}
    methods = {new.rules[k].operator for r in support for k in r.rules}
    if not used.issuperset(added) or not methods.issuperset(activate):
        return "unused"
    return "accepted"


class _Trials:
    """One shared observation store and one budget across all versions."""

    def __init__(self, app, task, facts, reader, proposer, bind, limits, max_trials, max_new_axes,
                 simplify):
        self.root, self.task = app, task
        self.facts = {} if facts is None else dict(facts)
        self.reader, self.proposer = reader, proposer
        self.bindings = _Bindings(app, bind)
        self.remaining = limits
        self.max_trials, self.max_new_axes = max_trials, max_new_axes
        self.simplify = simplify
        self.evidence, self.history = {}, []

    def limit(self):
        if len(self.history)-1 >= self.max_trials:
            return "trial_limit"
        if not self.remaining.checks:
            return "check_limit"
        return None

    def run(self, candidate, parent=None, previous=None, hypotheses=(), added=()):
        execution = _Execution(candidate, self.task, self.facts, self.reader, self.proposer,
                               None, self.remaining, evidence=self.evidence)
        result = execution.run()
        budget = self.remaining.read_budget
        self.remaining = replace(self.remaining, checks=self.remaining.checks-execution.checks,
                                 read_budget=None if budget is None else budget-result.spent)
        prior = previous.answers if previous is not None else {}
        gained = tuple(k for k in result.answers if k not in prior)
        lost = tuple(k for k in prior if k not in result.answers)
        activate = {k for h in hypotheses for k in h.activate}
        decision = ("baseline" if previous is None else
                    _decision(parent, previous, candidate, result, gained, lost, added, activate))
        score = sum(self.task.weights[k] for k in result.answers)
        self.history.append(Trial(candidate.version, parent.version if parent else None,
                                  hypotheses[0] if hypotheses else None, added, result.status,
                                  decision, gained, lost, score, result.spent, execution.checks,
                                  tuple(execution.reused), result.conflict, hypotheses[1:]))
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

    def finish(self, current, result, reason, comparison=None):
        if reason in ("conflict", "outside"):
            return Evolution(self.root, None, reason, tuple(self.history), comparison=comparison)
        reduction = None
        if self.simplify and reason == "resolved":
            reduction = reduce_verified(current, result, self.evidence, self.remaining)
            if reduction.status in ("conflict", "outside", "replay_failed"):
                if comparison is not None:
                    comparison = replace(comparison, status=reduction.status, optimal=False,
                                         selected=None, frontier=())
                return Evolution(self.root, None, reduction.status, tuple(self.history),
                                 reduction, comparison)
        # A failed replay must not leave any step of the proposed path adopted.
        if comparison is not None:
            for index in comparison.selected_path:
                self.history[index] = replace(self.history[index], decision="accepted")
        return Evolution(current, result, reason, tuple(self.history), reduction, comparison)


def _greedy(trials, result):
    current = trials.root
    while result.status in ("needs_evidence", "needs_confirmation", "no_candidate"):
        report = current.reflect(trials.task, result, limits=trials.remaining)
        if not report.complete:
            return trials.finish(current, result, report.findings[0].reason)
        choices = group_changes(report, result.missing)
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
            limit = trials.limit()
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


def evolve(app, task, facts, reader, proposer, bind, limits, max_trials, max_new_axes, simplify,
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
    if strategy not in ("greedy", "joint", "adaptive"):
        raise ValueError("试用策略应为 greedy、joint 或 adaptive")
    if type(answer_loss) is not int or answer_loss < 0 or (answer_loss and strategy == "greedy"):
        raise ValueError("允许的答案权重损失必须是非负整数，仅 joint 和 adaptive 可设置非零损失")
    if simplify or strategy != "greedy":
        limits = replace(limits, review="all")
    trials = _Trials(app, task, facts, reader, proposer, bind, limits, max_trials, max_new_axes,
                     simplify)
    initial = trials.run(app)
    if strategy != "greedy":
        return compare(trials, initial, answer_loss, strategy)
    return _greedy(trials, initial)
