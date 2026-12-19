"""Compare initial unions or successive grounded extensions on shared evidence."""

from dataclasses import dataclass, replace
from heapq import heappop, heappush

from .contracts import Comparison, FrontierPoint, Result, same
from .engine import Lantern


def group_changes(report, missing):
    """One domain change can serve several goals. Try identical changes only once."""
    groups = {}
    for i, h in enumerate(report.hypotheses):
        if h.goal in missing:
            signature = frozenset(h.requests), h.activate
            groups.setdefault(signature, []).append(i)
    task = report.task

    def rank(indices):
        goals = {report.hypotheses[i].goal for i in indices}
        h = report.hypotheses[indices[0]]
        return (-len(goals.intersection(task.protected)), -sum(task.weights[g] for g in goals),
                len(h.requests), len(h.activate), not any(i in report.recommended for i in indices),
                len(h.steps), indices[0])

    return sorted(groups.values(), key=rank)


def _bundles(report, groups, max_axes, limit):
    """Construct each feasible union once, retaining one recipe for its expansion."""
    moves = []
    constrained = False
    for group in groups:
        h = report.hypotheses[group[0]]
        if max_axes is not None and len(h.requests) > max_axes:
            constrained = True
            continue
        goals = frozenset(report.hypotheses[i].goal for i in group)
        moves.append((group[0], frozenset(q.key for q in h.requests), frozenset(h.activate), goals))

    empty = (frozenset(), frozenset())
    states = {empty: ()}
    work = 0
    complete = True
    for i, requests, activate, _ in moves:
        # Each transition adds the next change to a subset of earlier changes.
        # Repeated unions and oversized branches also count toward the work limit.
        for (keys, ops), indices in tuple(states.items()):
            if work >= limit:
                complete = False
                break
            work += 1
            new_keys = keys | requests
            if max_axes is not None and len(new_keys) > max_axes:
                constrained = True
                continue
            signature = (new_keys, ops | activate)
            if signature not in states or len(indices)+1 < len(states[signature]):
                states[signature] = indices+(i,)
        if not complete:
            break
    del states[empty]
    task = report.task

    def rank(signature):
        # Potential coverage orders trials only. It never scores an answer.
        keys, ops = signature
        covered = set()
        for _, required, methods, goals in moves:
            if required <= keys and methods <= ops:
                covered.update(goals)
        return (-len(covered.intersection(task.protected)), -sum(task.weights[g] for g in covered),
                len(keys), len(ops), states[signature])

    return [states[s] for s in sorted(states, key=rank)], complete, constrained


@dataclass(frozen=True)
class _Version:
    app: Lantern
    result: Result
    point: FrontierPoint
    slots: frozenset = frozenset()


def _point(task, i, trial, app, result, prior=None):
    # A cached observation still has a cost on a future fresh read. Do not
    # reward a candidate simply for being tried later than a competing one.
    added = trial.added
    activate = tuple(dict.fromkeys(k for h in trial.hypotheses for k in h.activate))
    path = ()
    if prior is not None:
        path = prior.path + (i,)
        added = prior.added + added
        activate = prior.activate + activate
    cost = sum(app.axes[k].cost for k in added)
    answered = tuple(k for k in task.goals if k in result.answers)
    return FrontierPoint(i, answered, len(set(task.protected).intersection(answered)),
                         trial.score, added, cost, activate, path)


def _rank(point):
    return (-point.protected, -point.score, point.cost, len(point.activate), point.trial)


def _frontier(levels):
    """Keep a point only if extra axes increase protected or weighted coverage."""
    points = []
    for size in sorted(levels):
        point = levels[size].point
        if not points or (point.protected, point.score) > (points[-1].protected, points[-1].score):
            points.append(point)
    return tuple(points)


def _abstained(result):
    return result.status == "no_candidate" and any(
        p.status == "pending" for audit in result.audit for p in audit.paths)


class _Agenda:
    """Keep promising branches available even when their current scores tie."""

    def __init__(self, trials, strategy):
        self.trials = trials
        self.strategy = strategy
        self.pending = []
        self.accepted = set()
        self.candidates = self.duplicates = self.work = 0
        self.status = "complete"
        self.constrained = False

    def _queue(self, parent, report, indices, priority=(), signature=None):
        self.candidates += 1
        heappush(self.pending, (priority, self.candidates, parent, report, indices, signature))

    def extend(self, parent):
        result = parent.result
        if result.status == "resolved":
            return
        if _abstained(result):
            self.status = "not_proposed"
            return
        if result.status not in ("needs_evidence", "needs_confirmation", "no_candidate"):
            self.status = result.status
            return
        task, limits = self.trials.task, self.trials.remaining
        report = parent.app.reflect(task, result, limits=limits)
        if not report.complete:
            self.status = report.findings[0].reason
            return
        groups = group_changes(report, result.missing)
        cap = self.trials.max_new_axes
        if self.strategy == "joint":
            plans, complete, self.constrained = _bundles(report, groups, cap, limits.search_limit)
            if not complete:
                self.status = "search_limit"
            for indices in plans:
                self._queue(parent, report, indices)
            return

        # One step is a complete hypothesis, possibly a pair of independent
        # proofs. All parents draw on the same transition budget.
        for group in groups:
            if self.work >= limits.search_limit:
                self.status = "search_limit"
                break
            self.work += 1
            h = report.hypotheses[group[0]]
            slots = parent.slots.union((q.field, q.ordinal) for q in h.requests)
            if cap is not None and len(slots) > cap:
                self.constrained = True
                continue
            methods = frozenset(parent.point.activate).union(h.activate)
            goals = set(parent.point.answered).union(report.hypotheses[i].goal for i in group)
            priority = (-len(goals.intersection(task.protected)), -sum(task.weights[g] for g in goals),
                        len(slots), len(methods))
            self._queue(parent, report, (group[0],), priority, (slots, methods))

    def __iter__(self):
        while self.pending:
            _, _, parent, report, indices, signature = heappop(self.pending)
            # The usefulness of a step depends on its parent. A rejected
            # transition must not preclude another way into the same domain.
            if signature in self.accepted:
                self.duplicates += 1
                continue
            yield parent, report, indices, signature


def compare(trials, original, answer_loss, strategy="joint"):
    """Verify on each version's own parent, then select one cumulative plan."""
    app, task, history = trials.root, trials.task, trials.history
    baseline = _Version(app, original, _point(task, 0, history[0], app, original))
    levels = {0: baseline}
    observed_answers = dict(original.answers)
    agenda = _Agenda(trials, strategy)
    pruned = 0

    def summary(reason, frontier=()):
        observed = tuple(k for k in trials.evidence if k not in app.axes)
        return Comparison(reason, agenda.candidates, len(history)-1, pruned, answer_loss,
                          None, frontier, reason == "complete", observed, strategy, agenda.duplicates)

    def abort(reason):
        return trials.finish(app, original, reason, summary(reason))

    if original.status in ("conflict", "outside"):
        return abort(original.status)
    agenda.extend(baseline)

    for parent, report, indices, signature in agenda:
        requests = dict.fromkeys(q for i in indices for q in report.hypotheses[i].requests)
        if any(trials.bindings.unknown(q, trials.evidence) for q in requests):
            # Every added input must support a gained answer; an already
            # unavailable mandatory observation makes this union ineligible.
            pruned += 1
            continue
        limit = trials.limit()
        if limit:
            agenda.status = limit
            break
        budget = trials.remaining.read_budget
        if budget is not None:
            axes = [trials.bindings.axis(q) for q in requests]
            if sum(a.cost for a in axes if a.key not in trials.evidence) > budget:
                # Even before allowing for other premises, this whole bundle
                # cannot be justified. Save the reads for smaller alternatives.
                pruned += 1
                agenda.status = "read_limit"
                continue
        candidate, result = trials.attempt(parent.app, parent.result, report, indices)
        trial = history[-1]
        if trial.decision in ("conflict", "outside"):
            return abort(trial.decision)
        if result is None:
            agenda.status = trial.status
            continue

        # Two incompatible answers can occur in separate versions even if
        # the axis cap prevents ever trying their union.
        conflict = tuple(k for k, v in result.answers.items()
                         if k in observed_answers and not same(v, observed_answers[k]))
        if conflict:
            history[-1] = replace(trial, decision="conflict", conflict=conflict)
            return abort("conflict")
        observed_answers.update(result.answers)
        if trial.decision == "incomplete":
            agenda.status = trial.status
            continue
        if _abstained(result):
            agenda.status = "not_proposed"
        if trial.decision != "accepted":
            continue
        history[-1] = replace(trial, decision="alternative")
        point = _point(task, len(history)-1, trial, candidate, result, parent.point)
        child = _Version(candidate, result, point, signature[0] if signature else frozenset())
        size = len(point.added)
        if size not in levels or _rank(point) < _rank(levels[size].point):
            levels[size] = child
        if strategy == "adaptive":
            # Dominance in the output table says nothing about future reuse.
            agenda.accepted.add(signature)
            agenda.extend(child)

    status = agenda.status
    comparison = summary(status, _frontier(levels))
    peak = comparison.frontier[-1]
    selected = comparison.point_for(answer_loss)
    winner = levels[len(selected.added)]
    result = winner.result
    comparison = replace(comparison, selected=selected.trial)
    if result.status == "resolved":
        reason = "resolved"
    elif selected.score < peak.score:
        reason = "within_loss"
    elif status != "complete":
        reason = status
    elif agenda.constrained:
        reason = "axis_limit"
    elif agenda.candidates and not selected.trial:
        reason = "no_gain"
    else:
        reason = result.status
    return trials.finish(winner.app, result, reason, comparison)
