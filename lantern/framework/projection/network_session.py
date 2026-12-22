"""Run a projection network on the evidence of one inquiry revision."""

from collections.abc import Mapping
from dataclasses import dataclass

from ..evaluation.conditions import _condition_bit
from ..contracts import Exportable, Observation, frozen, names
from .projection_network import NetworkReview, ProjectionNetwork


@dataclass(frozen=True)
class NetworkExecution(Exportable):
    status: str
    network: str
    scope: tuple
    review: NetworkReview | None
    evidence: Mapping[str, Observation]
    read: tuple[str, ...]
    reused: tuple[str, ...]
    spent: int
    withdrawn: tuple[str, ...]
    next_axis: str | None = None

    @property
    def state(self):
        return self.review.state if self.status == "settled" else None

    @property
    def observed(self):
        return frozen({k: obs.value for k, obs in self.evidence.items() if obs.status == "known"})


class NetworkSession:
    """Withdrawal is local to this review. The inquiry's raw history remains intact."""

    def __init__(self, session, network):
        if not isinstance(network, ProjectionNetwork):
            raise TypeError("expected a ProjectionNetwork")
        if any(session._app.axes.get(a.key) != a for a in network.axes):
            raise ValueError("a projection network requires its exact registered axes")
        if session._last_task is None:
            raise ValueError("ask a task before binding a projection network")
        self._session = session
        self._network = network
        self._scope = self._current_scope()
        self._epoch = session._evidence_epoch
        self._axes = {a.key: a for a in network.axes}
        self._withdrawn = set()

    def _current_scope(self):
        task = self._session._last_task
        return (self._session._app.version, task.subject if task else None,
                task.revision if task else None)

    def _changed(self):
        return (self._epoch is not self._session._evidence_epoch
                or self._current_scope() != self._scope)

    def advance(self, *, read_budget=None, withdraw=()):
        """Recompute from live observations. Each call has a fresh incremental budget."""
        if read_budget is not None and (type(read_budget) is not int or read_budget < 0):
            raise ValueError("read_budget must be a nonnegative integer")
        withdrawn = names(withdraw)
        if set(withdrawn).difference(self._axes):
            raise ValueError("unknown axis in withdrawal")
        if not self._session._lock.acquire(blocking=False):
            raise RuntimeError("同一会话的上一轮核查尚未完成")
        try:
            return self._advance(read_budget, withdrawn)
        finally:
            self._session._lock.release()

    def _advance(self, budget, withdrawn):
        session, network = self._session, self._network
        read, reused, spent = [], [], 0
        evidence, bits = {}, {}

        def stop(status, review=None, next_axis=None):
            return NetworkExecution(status, network.fingerprint, self._scope, review,
                                    frozen(evidence), tuple(read), tuple(reused), spent,
                                    tuple(sorted(self._withdrawn)), next_axis)

        if self._changed():
            return stop("stale")
        self._withdrawn.update(withdrawn)
        task = session._last_task
        for key in self._axes:
            if key in self._withdrawn:
                continue
            obs = session._observations.get(key)
            if obs is None and session._facts.get(key) is not None:
                obs = Observation("known", session._facts[key], task.subject)
            if obs is not None:
                evidence[key] = obs
                reused.append(key)
                if obs.status == "known":
                    bits[key] = _condition_bit(obs.value)

        while True:
            review = network.inspect(bits)
            if not review.pending:
                return stop("settled", review)
            for key in review.pending:
                if key in evidence and evidence[key].status in ("conflict", "outside"):
                    return stop(evidence[key].status, review)
            key = next((k for k in review.pending if k not in self._withdrawn and k not in evidence), None)
            if key is None:
                status = "unknown" if any(k in evidence for k in review.pending) else "needs_evidence"
                return stop(status, review)
            if session._reader is None:
                return stop("needs_evidence", review, key)
            axis = self._axes[key]
            if budget is not None and spent + axis.cost > budget:
                return stop("read_limit", review, key)
            obs = session._reader(task, axis)
            if not isinstance(obs, Observation):
                raise TypeError("reader must return an Observation")
            read.append(key)
            spent += axis.cost
            if self._changed():
                return stop("stale")
            if obs.status == "known":
                bits[key] = _condition_bit(obs.value)
            evidence[key] = session._observations[key] = obs
