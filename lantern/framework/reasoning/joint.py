"""Compare initial unions or successive grounded extensions on shared evidence."""

from dataclasses import dataclass, replace
from heapq import heappop, heappush

from ..contracts import Comparison, FrontierPoint, Result, same
from ..engine import Lantern
from .reduction import ProofChoice, choose_proofs, minimum_union, observation_sets, proof_inputs, proof_options


def group_changes(report, missing, preference=None):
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
        recall = preference([report.hypotheses[i] for i in indices]) if preference else ()
        return (-len(goals.intersection(task.protected)), -sum(task.weights[g] for g in goals),
                len(h.requests), len(h.activate), recall, not any(i in report.recommended for i in indices),
                len(h.steps), indices[0])

    return sorted(groups.values(), key=rank)


def _support_estimator(baseline, report, trials, allowance):
    """Estimate the whole task without binding a slot, reading or running a rule."""
    app = baseline.app
    existing, discouraged = {}, set()
    for audit in baseline.result.audit:
        if audit.goal not in baseline.result.answers:
            continue
        # A previously unselected proof can share more with a new route.
        proofs, _ = proof_options(audit, report.route_limit, baseline.result.task.origins)
        existing[audit.goal] = observation_sets(proofs)
        failed = {app.rules[k].operator for p in audit.paths for k in p.blocked}
        passed = {app.rules[k].operator for p in audit.paths if p.status == "supported"
                  for k in p.route.rules}
        discouraged.update((audit.goal, op) for op in failed - passed if op is not None)

    # A different expression can invoke the same inapplicable operation.
    # Don't predict a saving from it on this goal, but still try the bundle.
    options = {i: (h.goal, proof_inputs(h.routes))
               for i, h in enumerate(report.hypotheses)
               if not any((h.goal, step.operator) in discouraged for step in h.steps)}

    # A temporary ask_N can refer to different fields across questions.
    # Translate existing bindings into this report's labels, never the reverse.
    axes = dict(app.axes)
    for h in report.hypotheses:
        for q in h.requests:
            bound = trials.bindings.bound.get((q.field, q.ordinal))
            if bound is not None:
                axes[q.key] = bound
    known, unavailable = set(), set()
    for label, axis in axes.items():
        obs = trials.evidence.get(axis.key, trials.archive.get(axis.key))
        if obs is not None:
            (known if obs.status == "known" else unavailable).add(label)

    def rank(inputs):
        # Estimate unbound costs at their minimum. A cache hit can break a
        # tie, but it never discounts future cost or provides confirmation.
        cost = sum(axes[k].cost if k in axes else 1 for k in inputs)
        return len(inputs), cost, len(inputs & unavailable), len(inputs - known)

    def estimate(indices):
        proposed = {}
        for i in indices:
            if i in options:
                goal, inputs = options[i]
                proposed.setdefault(goal, []).append(inputs)
        choices = dict(existing)
        for goal, additions in proposed.items():
            choices[goal] = existing.get(goal, ()) + tuple(additions)
        inputs, _, _ = minimum_union(tuple(choices.values()), rank, allowance)
        return rank(inputs)

    return estimate


def _bundles(report, groups, trials, parent):
    """Construct each feasible union once, retaining one recipe for its expansion."""
    max_axes, limit = trials.max_new_axes, trials.remaining.search_limit
    moves = []
    constrained = False
    for group in groups:
        h = report.hypotheses[group[0]]
        if max_axes is not None and len(h.requests) > max_axes:
            constrained = True
            continue
        goals = frozenset(report.hypotheses[i].goal for i in group)
        moves.append((group, frozenset(q.key for q in h.requests), frozenset(h.activate), goals))

    empty = (frozenset(), frozenset())
    states = {empty: ()}
    work = 0
    complete = True
    for group, requests, activate, _ in moves:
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
                states[signature] = indices+(group[0],)
        if not complete:
            break
    del states[empty]
    task = report.task
    answered = parent.point.answered if trials.alternatives else ()
    estimate = None
    if trials.alternatives and states:
        # Share a single planning allowance across all bundles. Truncating a
        # scheduling hint must neither prune a trial nor certify its result.
        estimate = _support_estimator(parent, report, trials, limit // len(states))

    def rank(signature):
        keys, ops = signature
        covered, enabled = set(answered), []
        for group, required, methods, goals in moves:
            if required <= keys and methods <= ops:
                covered.update(goals)
                if estimate is not None:
                    enabled.extend(group)
        support = estimate(enabled) if estimate is not None else ()
        return (-len(covered.intersection(task.protected)), -sum(task.weights[g] for g in covered),
                support, len(keys), len(ops), states[signature])

    return [states[s] for s in sorted(states, key=rank)], complete, constrained


@dataclass(frozen=True)
class _Version:
    app: Lantern
    result: Result
    point: FrontierPoint
    slots: frozenset = frozenset()
    choice: ProofChoice | None = None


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
    if point.retained is not None:
        return (-point.protected, -point.score, point.retained_cost, len(point.added),
                point.cost, len(point.activate), point.trial)
    return (-point.protected, -point.score, point.cost, len(point.activate), point.trial)


def _size(point):
    return len(point.added if point.retained is None else point.retained)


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
        minimal = self.trials.alternatives
        if result.status == "resolved" and not minimal:
            return
        if _abstained(result):
            self.status = "not_proposed"
            return
        if result.status not in ("resolved", "needs_evidence", "needs_confirmation", "no_candidate"):
            self.status = result.status
            return
        task, limits = self.trials.task, self.trials.remaining
        report = parent.app.reflect(task, result, limits=limits, alternatives=minimal)
        if not report.complete:
            self.status = report.findings[0].reason
            return
        groups = group_changes(report, task.goals if minimal else result.missing,
                               self.trials.preference if self.strategy == "adaptive" else None)
        cap = self.trials.max_new_axes
        if self.strategy == "joint" or minimal:
            plans, complete, self.constrained = _bundles(report, groups, self.trials, parent)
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
    exact = True

    levels, reference, blocked = {}, (), None

    def consider(candidate, result, prior=None, slots=frozenset()):
        nonlocal exact, reference, blocked
        point = _point(task, len(history)-1, history[-1], candidate, result, prior)
        choice = None
        if trials.alternatives or task.preserve:
            choice = choose_proofs(candidate, result, trials.remaining)
            if task.preserve:
                reference = max(reference, (point.protected, point.score))
            if choice.preservation is not None and choice.preservation.gaps:
                # This version can still be explored or expose a conflict.
                # It cannot compete for a place on the certified frontier.
                rejected = _Version(candidate, result, point, slots, choice)
                if blocked is None or _rank(point) < _rank(blocked.point):
                    blocked = rejected
                return rejected
            exact &= choice.optimal
            if trials.alternatives:
                used = proof_inputs(choice.routes)
                retained = tuple(k for k in candidate.axes if k in used)
                cost = sum(candidate.axes[k].cost for k in used)
                history[-1] = replace(history[-1], retained=retained, retained_cost=cost)
                point = replace(point, retained=retained, retained_cost=cost)
        child = _Version(candidate, result, point, slots, choice)
        size = _size(point)
        if size not in levels or _rank(point) < _rank(levels[size].point):
            levels[size] = child
        return child

    baseline = consider(app, original)
    observed_answers = dict(original.answers)
    agenda = _Agenda(trials, strategy)
    pruned = 0

    def summary(reason, frontier=()):
        observed = tuple(k for k in trials.evidence if k not in app.axes and k not in trials.archive)
        return Comparison(reason, agenda.candidates, len(history)-1, pruned, answer_loss,
                          None, frontier, reason == "complete", observed, strategy, agenda.duplicates,
                          reference)

    def abort(reason):
        return trials.finish(app, original, reason, summary(reason))

    if original.status in ("conflict", "outside"):
        return abort(original.status)
    agenda.extend(baseline)

    for parent, report, indices, signature in agenda:
        requests = dict.fromkeys(q for i in indices for q in report.hypotheses[i].requests)
        if any(trials.bindings.unknown(q, trials.evidence) for q in requests):
            # Every added input must support an answer. An already unavailable
            # mandatory observation makes this union ineligible.
            pruned += 1
            continue
        limit = trials.limit(requests)
        if limit:
            agenda.status = limit
            break
        budget = trials.remaining.read_budget
        if budget is not None:
            axes = [trials.bindings.axis(q) for q in requests]
            if sum(a.cost for a in axes
                   if a.key not in trials.evidence and a.key not in trials.archive) > budget:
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
        child = consider(candidate, result, parent.point, signature[0] if signature else frozenset())
        if strategy == "adaptive":
            # Dominance in the output table says nothing about future reuse.
            agenda.accepted.add(signature)
            agenda.extend(child)

    status = "search_limit" if not exact and agenda.status == "complete" else agenda.status
    comparison = summary(status, _frontier(levels))
    selected = comparison.point_for(answer_loss)
    if selected is None:
        reason = status if status != "complete" else "needs_premise_check"
        if agenda.constrained and status == "complete":
            reason = "axis_limit"
        # Known copies can fail confirmation before the stricter premise
        # check. Keep that gap visible without adopting the rejected answer.
        if blocked.result.status not in ("resolved", "needs_confirmation"):
            return trials.finish(app, original, reason if status != "complete" else original.status,
                                 replace(comparison, status=reason, optimal=False))
        return trials.unmet(original, blocked, replace(comparison, status=reason, optimal=False), reason)
    winner = levels[_size(selected)]
    result = winner.result
    comparison = replace(comparison, selected=selected.trial)
    if result.status == "resolved":
        reason = "resolved"
    elif selected.score < (reference[1] if reference else comparison.frontier[-1].score):
        reason = "within_loss"
    elif status != "complete":
        reason = status
    elif agenda.constrained:
        reason = "axis_limit"
    elif agenda.candidates and not selected.trial:
        reason = "no_gain"
    else:
        reason = result.status
    return trials.finish(winner.app, result, reason, comparison, winner.choice)
