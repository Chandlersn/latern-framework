"""Question-dependent activation over a fixed domain and evidence revision."""

from dataclasses import replace
from threading import Lock

from .contracts import Focus, Limits, frozen
from .distillation import distill
from .evolution import _prepare, _route_key, _search


class InquirySession:
    """Keep raw observations and semantic bindings between sequential questions."""

    def __init__(self, app, facts=None, *, reader=None, proposer=None, bind=None):
        self._app = app
        self._facts = {} if facts is None else dict(facts)
        self._reader, self._proposer, self._bind = reader, proposer, bind
        self._scope = None
        self._lock = Lock()
        self._observations = {}
        self._bound = {}
        self._supports = {}
        self._questions = []
        self._enabled = set()
        self._confirmed = set()
        self._active = ()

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
            self._observations.clear()
            self._bound.clear()
            self._supports.clear()
            self._questions.clear()
            self._enabled.clear()
            self._confirmed.clear()
            self._active = ()
            return outcome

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
