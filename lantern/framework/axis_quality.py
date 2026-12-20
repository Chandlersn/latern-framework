"""Auditable axis feedback and quality lifecycle state."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from collections.abc import Mapping
from math import isfinite
import re

from .agent_contracts import AxisSpec
from .contracts import Exportable, fingerprint, name


_OUTCOMES = ("accepted", "useful", "wrong", "insufficient", "path_error", "question_error")
_STATUSES = ("experimental", "active", "dormant", "quarantined", "retired")
_DELTAS = {
    "accepted": 0.0,
    "useful": 0.0,
    "wrong": -0.20,
    "insufficient": -0.05,
    "path_error": 0.0,
    "question_error": -0.10,
}


def _digest(value):
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise ValueError("axis fingerprint must be a SHA-256 hex string")
    return value


@dataclass(frozen=True)
class AxisFeedback(Exportable):
    """One typed evaluation of an axis in a concrete task context."""

    feedback_id: str
    axis_key: str
    axis_fingerprint: str
    task_id: str
    context: str
    outcome: str
    source: str
    projection_id: str | None = None
    weight: int = 1

    def __post_init__(self):
        for value in (self.feedback_id, self.axis_key, self.task_id,
                      self.context, self.source):
            name(value)
        _digest(self.axis_fingerprint)
        if self.outcome not in _OUTCOMES:
            raise ValueError("unknown axis feedback outcome")
        if self.projection_id is not None:
            name(self.projection_id)
        if type(self.weight) is not int or self.weight < 1:
            raise ValueError("axis feedback weight must be a positive integer")

    @property
    def fingerprint(self):
        return fingerprint(self)


@dataclass(frozen=True)
class AxisQuality(Exportable):
    """Aggregated quality for one exact axis specification fingerprint."""

    axis_key: str
    axis_fingerprint: str
    status: str = "active"
    score: float = 1.0
    feedback_count: int = 0
    accepted: int = 0
    useful: int = 0
    wrong: int = 0
    insufficient: int = 0
    path_error: int = 0
    question_error: int = 0
    last_feedback_id: str | None = None

    def __post_init__(self):
        name(self.axis_key)
        _digest(self.axis_fingerprint)
        if self.status not in _STATUSES:
            raise ValueError("unknown axis quality status")
        if type(self.score) not in (int, float) or not isfinite(self.score) or not 0 <= self.score <= 1:
            raise ValueError("axis quality score must be finite and between zero and one")
        counters = (self.feedback_count, self.accepted, self.useful, self.wrong,
                    self.insufficient, self.path_error, self.question_error)
        if any(type(value) is not int or value < 0 for value in counters):
            raise ValueError("axis quality counters must be non-negative integers")
        if self.feedback_count != sum(counters[1:]):
            raise ValueError("axis quality feedback count does not match outcomes")
        if self.last_feedback_id is not None:
            name(self.last_feedback_id)

    def apply(self, feedback):
        if not isinstance(feedback, AxisFeedback):
            raise TypeError("feedback must be an AxisFeedback")
        if (feedback.axis_key, feedback.axis_fingerprint) != (
                self.axis_key, self.axis_fingerprint):
            raise ValueError("feedback belongs to another axis specification")
        field = feedback.outcome
        updated = replace(
            self,
            score=max(0.0, min(1.0, self.score + _DELTAS[field] * feedback.weight)),
            feedback_count=self.feedback_count + feedback.weight,
            **{field: getattr(self, field) + feedback.weight},
            last_feedback_id=feedback.feedback_id,
        )
        return updated

    def recommend_status(self, *, quarantine_at=0.5, retire_at=0.2,
                         minimum_feedback=3):
        if (type(quarantine_at) not in (int, float)
                or not isfinite(quarantine_at) or not 0 <= quarantine_at <= 1):
            raise ValueError("quarantine threshold must be between zero and one")
        if (type(retire_at) not in (int, float)
                or not isfinite(retire_at) or not 0 <= retire_at <= quarantine_at):
            raise ValueError("retire threshold must not exceed quarantine threshold")
        if type(minimum_feedback) is not int or minimum_feedback < 1:
            raise ValueError("minimum feedback must be a positive integer")
        if self.feedback_count < minimum_feedback:
            return self.status
        if self.score <= retire_at:
            return "retired"
        if self.score <= quarantine_at:
            return "quarantined"
        return "active" if self.status not in ("experimental", "dormant") else self.status

    @property
    def eligible(self):
        return self.status in ("experimental", "active") and self.score > 0


@dataclass(frozen=True)
class AxisQualityStore(Exportable):
    """Immutable registry of axis quality and typed feedback events."""

    qualities: tuple[AxisQuality, ...] = field(default=())
    feedback: tuple[AxisFeedback, ...] = field(default=())

    def __post_init__(self):
        qualities = tuple(self.qualities)
        feedback = tuple(self.feedback)
        if any(not isinstance(item, AxisQuality) for item in qualities):
            raise TypeError("qualities must contain AxisQuality values")
        if any(not isinstance(item, AxisFeedback) for item in feedback):
            raise TypeError("feedback must contain AxisFeedback values")
        qualities = tuple(sorted(qualities, key=lambda item: item.axis_key))
        feedback = tuple(sorted(feedback, key=lambda item: item.feedback_id))
        by_axis = {}
        for item in qualities:
            if item.axis_key in by_axis:
                raise ValueError("axis quality keys must be unique")
            by_axis[item.axis_key] = item
        by_feedback = {}
        for item in feedback:
            previous = by_feedback.get(item.feedback_id)
            if previous is not None:
                raise ValueError("feedback ids must be unique")
            by_feedback[item.feedback_id] = item
            quality = by_axis.get(item.axis_key)
            if quality is None or quality.axis_fingerprint != item.axis_fingerprint:
                raise ValueError("feedback does not match a registered axis quality")
        object.__setattr__(self, "qualities", qualities)
        object.__setattr__(self, "feedback", feedback)

    @property
    def fingerprint(self):
        return fingerprint(self)

    def register(self, spec, *, status="active"):
        if not isinstance(spec, AxisSpec):
            raise TypeError("spec must be an AxisSpec")
        if status not in _STATUSES:
            raise ValueError("unknown axis quality status")
        current = next((item for item in self.qualities if item.axis_key == spec.key), None)
        if current is not None:
            if current.axis_fingerprint != spec.fingerprint:
                raise ValueError("axis key is already registered with another fingerprint")
            return self
        return AxisQualityStore(self.qualities + (AxisQuality(spec.key, spec.fingerprint, status),),
                                self.feedback)

    def record(self, item):
        if not isinstance(item, AxisFeedback):
            raise TypeError("item must be an AxisFeedback")
        existing = next((entry for entry in self.feedback
                         if entry.feedback_id == item.feedback_id), None)
        if existing is not None:
            if existing.fingerprint != item.fingerprint:
                raise ValueError("feedback id is already used by another event")
            return self
        quality = self.quality(item.axis_key)
        updated = quality.apply(item)
        qualities = tuple(updated if entry.axis_key == item.axis_key else entry
                          for entry in self.qualities)
        return AxisQualityStore(qualities, self.feedback + (item,))

    def quality(self, axis_key):
        name(axis_key)
        for item in self.qualities:
            if item.axis_key == axis_key:
                return item
        raise KeyError("unknown axis quality")

    def eligible(self, axis_key):
        return self.quality(axis_key).eligible

    def set_status(self, axis_key, status):
        name(axis_key)
        if status not in _STATUSES:
            raise ValueError("unknown axis quality status")
        self.quality(axis_key)
        return AxisQualityStore(
            tuple(replace(item, status=status) if item.axis_key == axis_key else item
                  for item in self.qualities),
            self.feedback,
        )

    @classmethod
    def from_dict(cls, payload):
        if not isinstance(payload, Mapping) or set(payload) != {"qualities", "feedback"}:
            raise ValueError("axis quality payload has an unexpected shape")
        try:
            qualities = tuple(AxisQuality(**item) for item in payload["qualities"])
            feedback = tuple(AxisFeedback(**item) for item in payload["feedback"])
        except (TypeError, ValueError) as error:
            raise ValueError("axis quality payload is invalid") from error
        return cls(qualities, feedback)
