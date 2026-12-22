"""Question-dependent activation over a fixed domain and evidence revision."""

from dataclasses import replace
from threading import Lock

from .challenge import challenge
from ..contracts import Focus, Limits, frozen
from ..evaluation.conditions import ConditionReduction
from .contrast import Contrast, inquiry_gaps
from .distillation import distill
from .evolution import _prepare, _route_key, _search
from ..evaluation.interaction import snapshot


class InquirySession:
    """Keep raw observations and semantic bindings between sequential questions."""

    def __init__(self, app, facts=None, *, reader=None, proposer=None, bind=None):
        self._app = app
        self._facts = {} if facts is None else dict(facts)
        self._reader, self._proposer, self._bind = reader, proposer, bind
        self._scope = None
        self._lock = Lock()
        self._clear()

    def _clear(self):
        # A later question can reuse the same subject and revision after a
        # dispute. Bindings to the discarded evidence must still expire.
        self._evidence_epoch = object()
        self._last_task = None
        self._pending = None
        self._reviewed = False
        self._last_check = None
        self._gaps = ()
        self._observations = {}
        self._bound = {}
        self._supports = {}
        self._questions = []
        self._enabled = set()
        self._confirmed = set()
        self._active = ()

    @property
    def inquiry_gaps(self):
        """Structural feedback from the last review, without its answers."""
        return self._gaps

    def investigate(self, contrast, *, limits=Limits(), adaptive=True):
        """Use the last review's gaps to ask questions. Only raw readings persist."""
        if not isinstance(contrast, Contrast):
            raise TypeError("需要 Contrast 参考表")
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("同一会话的上一轮核查尚未完成")
        try:
            trigger = next((g for g in self._gaps if g.goal == contrast.schema.goal), None)
            observations = dict(self._observations)
            report = contrast._investigate(self._app, self._last_task, trigger, observations,
                                           self._facts, self._reader, limits, adaptive)
            if report.status in ("outside", "conflict"):
                self._clear()
            else:
                self._observations = observations
                can_review = report.status in ("reference_agreement", "round_limit", "read_limit")
                self._pending = (contrast, report) if can_review else None
                self._reviewed = False
                self._last_check = None
            return report
        finally:
            self._lock.release()

    def challenge(self, *, limits=Limits(read_budget=0), scope="without_one"):
        """Review a unanimous vote. Scope auto also covers a strict majority at a limit."""
        return self._check(limits, scope)

    def _projection_view(self, app, reference, scope):
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("同一会话的上一轮核查尚未完成")
        try:
            if self._app is not app or (self._pending and self._pending[0] is not reference):
                raise ValueError("重新投影需要使用同一领域与参考表")
            view, status = snapshot(self._pending, self._reviewed, self._last_check,
                                    self._observations, scope)
            return self._last_task.subject if self._last_task else None, view, status
        finally:
            self._lock.release()

    def _preview(self, app, reference, limits, scope):
        """Bind a quote to this investigation without consulting the next reading."""
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("同一会话的上一轮核查尚未完成")
        try:
            if self._app is not app or (self._pending and self._pending[0] is not reference):
                raise ValueError("复查预算必须使用校准时的领域与参考表")
            if self._pending is None or self._reviewed:
                return None, None, None, "already_reviewed" if self._pending else "not_applicable"
            check = challenge(self._pending, app, self._last_task, self._observations,
                              {}, None, limits, scope, preview=True)
            return self._last_task.subject, self._pending, check, check.status
        finally:
            self._lock.release()

    def _check(self, limits, scope, pending=None, quote=None):
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("同一会话的上一轮核查尚未完成")
        try:
            if pending is not None:
                if pending is not self._pending or self._reviewed:
                    return None
                current = challenge(pending, self._app, self._last_task, self._observations,
                                    {}, None, limits, scope, preview=True)
                if current != quote:
                    return None
                self._reviewed = True
            observations = dict(self._observations)
            check = challenge(self._pending, self._app, self._last_task, observations,
                              self._facts, self._reader, limits, scope)
            if check.status in ("outside", "conflict"):
                self._clear()
            else:
                self._observations = observations
                if check.step and check.status != "needs_evidence":
                    self._reviewed = True
                    self._last_check = check
            return check
        finally:
            self._lock.release()

    def condition_tree(self, reduction, bindings=None):
        """Bind a frozen condition tree to domain axes for runtime execution.

        Execution reuses this session's recorded observations and reads new
        conditions through the same reader. It never changes the formal answer.
        """
        from ..evaluation.conditions import ConditionSession
        from ..projection.projection_table import ProjectionTable
        if isinstance(reduction, ProjectionTable):
            if bindings is not None or any(self._app.axes.get(a.key) != a for a in reduction.axes):
                raise ValueError("a projection table requires its exact registered axes")
            bindings = {i: a.key for i, a in enumerate(reduction.axes)}
        elif not isinstance(reduction, ConditionReduction):
            raise TypeError("expected a ConditionReduction or ProjectionTable")
        return ConditionSession(self, reduction, bindings)

    def projection_network(self, network):
        """Review several linked projections against the same raw observations."""
        from ..projection.network_session import NetworkSession
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("同一会话的上一轮核查尚未完成")
        try:
            return NetworkSession(self, network)
        finally:
            self._lock.release()

    def distill(self, *questions, max_axes=None, limits=Limits()):
        """Build an independent memory for these tasks or all verified questions."""
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("同一会话的上一轮核查尚未完成")
        try:
            return distill(self._app, self._scope, self._observations, self._bound,
                           self._enabled, self._confirmed, questions or self._questions,
                           max_axes, limits)
        finally:
            self._lock.release()

    def ask(self, task, *, limits=Limits(), max_trials=8, max_new_axes=None,
            strategy="adaptive", answer_loss=0):
        """Rebuild and check the current proofs, including competing versions."""
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("同一会话的上一轮核查尚未完成")
        try:
            return self._ask(task, limits, max_trials, max_new_axes, strategy, answer_loss)
        finally:
            self._lock.release()

    def _ask(self, task, limits, max_trials, max_new_axes, strategy, answer_loss):
        trials = _prepare(self._app, task, self._facts, self._reader, self._proposer,
                          self._bind, limits, max_trials, max_new_axes, True, strategy, answer_loss)
        scope = self._app.version, task.subject, task.revision
        if self._scope is not None and self._scope != scope:
            raise ValueError("连续提问只能使用同一领域版本、对象和材料修订号")

        # No earlier trial, answer, memory or selected graph is a premise.
        # Copy bindings so a failed attempt cannot change the session's names.
        trials.bindings.bound.update(self._bound)
        trials.bindings.taken.update(axis.key for axis in self._bound.values())
        trials.archive = self._observations
        trials.supports = self._supports
        outcome = _search(trials, strategy, answer_loss)
        self._scope = scope
        if outcome.result is None:
            # Do not let a later question silently reuse disputed material.
            self._clear()
            return outcome

        self._last_task = task
        self._pending = None
        self._last_check = None
        self._reviewed = False
        self._gaps = inquiry_gaps(outcome)
        previous = self._observations
        self._observations = {**previous, **trials.evidence}
        self._bound = trials.bindings.bound
        if outcome.reduction is None or outcome.reduction.plan is None:
            return outcome

        plan = outcome.reduction.plan
        if task not in self._questions:
            self._questions.append(task)
        self._confirmed.update(plan.confirmed)
        if outcome.app.domain is not None:
            self._enabled.update(op.key for op in outcome.app.domain.operators)
        active = set(plan.axes)
        by_goal = {}
        for route in plan.routes:
            by_goal.setdefault(route.goal, {}).update(dict.fromkeys(route.observations))
            key = _route_key(route, outcome.app.rules, {})
            self._supports.setdefault(route.goal, {})[key] = None
        dormant_by_goal = {}
        for goal, proofs in self._supports.items():
            other = dict.fromkeys(k for axes, _ in proofs for k in axes if k not in by_goal.get(goal, ()))
            if other:
                dormant_by_goal[goal] = tuple(other)
        focus = Focus(
            by_goal=frozen({g: tuple(keys) for g, keys in by_goal.items()}),
            dormant_by_goal=frozen(dormant_by_goal),
            active=plan.axes,
            dormant=tuple(k for k, obs in self._observations.items()
                          if obs.status == "known" and k not in active),
            awakened=tuple(k for k in plan.axes if k in previous and k not in self._active),
            slept=tuple(k for k in self._active if k not in active),
            read=tuple(k for k in trials.evidence if k not in previous),
            reused=tuple(k for k in trials.evidence if k in previous),
            unknown=tuple(k for k, obs in self._observations.items() if obs.status == "unknown"),
        )
        self._active = plan.axes
        return replace(outcome, focus=focus)
