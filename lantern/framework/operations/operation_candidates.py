"""Grounded, non-executable candidates for new operations.

A model or a discovery pass may submit an OperationCandidate as data. It never
carries callbacks and is never executable. A statically validated candidate can
later be compiled into an Operator by trusted code, provided the operation is
not already covered by an equivalent registered operator.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from ...theory import Principle
from ..contracts import Exportable, PartitionIdentity, fingerprint, name, names

# Only approved templates may appear. Arbitrary expressions and code are never
# accepted as candidate operations.
APPROVED_TEMPLATES = ("ratio", "difference", "product", "order", "before", "is", "cut")


def output_unit(template, slots):
    if template == "ratio":
        return "coefficient"
    if template == "difference":
        return slots[0][1]
    if template == "product":
        return "*".join(slot[1] for slot in slots)
    return "boolean"

_CANDIDATE_STATES = ("proposed", "validated", "dormant", "rejected", "superseded")


def _type(value):
    """Return a non-empty role/unit pair, or raise."""
    if not isinstance(value, tuple) or len(value) != 2:
        raise ValueError("operation slots must be (role, unit) pairs")
    role, unit = value
    name(role)
    name(unit)
    return role, unit


def validate_shape(template, inputs, output):
    """Apply the same dimension checks to host bindings and incoming data."""
    if template not in APPROVED_TEMPLATES:
        raise ValueError("unknown operation template")
    arity = 1 if template in ("is", "cut") else 2
    if not isinstance(inputs, tuple) or len(inputs) != arity:
        raise ValueError(f"{template} requires {arity} input slots")
    for slot in inputs:
        _type(slot)
    _type(output)
    if output[1] != output_unit(template, inputs):
        raise ValueError("output unit does not match approved template")
    if template in ("ratio", "difference", "before", "order") and inputs[0][1] != inputs[1][1]:
        raise ValueError("compared inputs require matching units")


@dataclass(frozen=True)
class OperationCandidate(Exportable):
    """A portable proposal for a new operation, with its evidence boundary."""

    key: str
    template: str
    inputs: tuple[tuple[str, str], ...]
    output: tuple[str, str]
    input_scope: str
    output_scope: str
    principle: Principle
    rationale: str
    source_scope: str
    partitions: tuple[PartitionIdentity, ...]
    status: str = "proposed"
    rejected_reason: str | None = field(default=None, metadata={"optional": True})
    input_keys: tuple[str, ...] = field(default=(), metadata={"optional": True})
    catalog_fingerprint: str | None = field(default=None, metadata={"optional": True})

    def __post_init__(self):
        name(self.key)
        name(self.rationale)
        name(self.source_scope)
        name(self.input_scope)
        name(self.output_scope)
        if self.catalog_fingerprint is not None:
            name(self.catalog_fingerprint)
        validate_shape(self.template, self.inputs, self.output)
        object.__setattr__(self, "input_keys", names(self.input_keys))
        if self.input_keys and len(self.input_keys) != len(self.inputs):
            raise ValueError("input keys must match operation slots")
        if not isinstance(self.principle, Principle):
            raise ValueError("an operation candidate needs a registered Principle")
        if not isinstance(self.partitions, tuple) or not self.partitions:
            raise ValueError("an operation candidate needs partition identities")
        if any(not isinstance(p, PartitionIdentity) for p in self.partitions):
            raise ValueError("candidate partitions must be PartitionIdentity values")
        if len(self.partitions) < 2 or len({p.source for p in self.partitions}) != len(self.partitions):
            raise ValueError("an operation candidate needs distinct partition sources")
        if self.status not in _CANDIDATE_STATES:
            raise ValueError("unknown operation candidate status")
        if self.rejected_reason is not None:
            name(self.rejected_reason)
        # No callable may ever be attached to a candidate.
        for value in self.__dict__.values():
            if callable(value):
                raise TypeError("operation candidates cannot carry executable callbacks")

    @classmethod
    def from_dict(cls, payload):
        """Rebuild a candidate from exported data. Callbacks are never accepted."""
        if not isinstance(payload, Mapping):
            raise TypeError("candidate payload must be a mapping")
        principle_payload = payload.get("principle")
        if isinstance(principle_payload, Principle):
            principle = principle_payload
        elif isinstance(principle_payload, dict):
            principle = Principle(**principle_payload)
        else:
            raise ValueError("candidate payload needs a principle")
        partitions = tuple(PartitionIdentity(**p) if isinstance(p, dict) else p
                           for p in payload.get("partitions", ()))
        if any(not isinstance(slot, (list, tuple)) for slot in payload["inputs"]) or not isinstance(
                payload["output"], (list, tuple)):
            raise ValueError("operation slots must be pairs")
        return cls(
            payload["key"], payload["template"],
            tuple(tuple(slot) for slot in payload["inputs"]),
            tuple(payload["output"]), payload["input_scope"], payload["output_scope"],
            principle, payload["rationale"], payload["source_scope"], partitions,
            payload.get("status", "proposed"), payload.get("rejected_reason"),
            names(payload.get("input_keys", ())),
            payload.get("catalog_fingerprint"),
        )

    @property
    def fingerprint(self):
        return fingerprint(self)

    @property
    def signature(self):
        """Stable identity used to detect equivalent registered operators."""
        return (self.template, self.inputs, self.output,
                self.input_scope, self.output_scope, self.principle.key)

    def equivalent_to(self, operator):
        """Return True when an Operator already covers this candidate."""
        expected = self.signature
        actual = (getattr(operator, "key", None), tuple(getattr(operator, "inputs", ())),
                  getattr(operator, "output", None))
        if actual != expected[:3]:
            return False
        for attr in ("input_scope", "output_scope"):
            if getattr(operator, attr, None) not in (None, getattr(self, attr)):
                return False
        principle = getattr(operator, "principle", None)
        return principle is None or principle == self.principle


@dataclass(frozen=True)
class OperationCandidateReview(Exportable):
    """Static review outcome. Does not compile or execute the candidate."""

    fingerprint: str
    status: str
    reasons: tuple[str, ...]
    equivalent_operators: tuple[str, ...]

    def __post_init__(self):
        name(self.fingerprint)
        if self.status not in ("accepted", "rejected", "duplicate"):
            raise ValueError("unknown candidate review status")
        object.__setattr__(self, "reasons", tuple(name(r) for r in self.reasons))
        object.__setattr__(self, "equivalent_operators", tuple(self.equivalent_operators))


def review_candidate(candidate, operators=()):
    """Check a candidate against static gates and existing operators.

    The function decides only eligibility. Compiling an Operator, if any, is a
    separate trusted step and is deliberately not performed here.
    """
    if not isinstance(candidate, OperationCandidate):
        raise TypeError("review_candidate needs an OperationCandidate")
    reasons = []
    if candidate.input_scope != candidate.output_scope:
        reasons.append("cross-scope transformation needs a registered binding")
    if candidate.status == "rejected":
        reasons.append("candidate already rejected")
    if candidate.status == "superseded":
        reasons.append("candidate superseded")
    if candidate.partitions and len({p.source for p in candidate.partitions}) < 2:
        reasons.append("no independent partition source")
    duplicates = tuple(op.key for op in operators
                       if candidate.equivalent_to(op))
    if duplicates:
        status = "duplicate"
    elif reasons:
        status = "rejected"
    else:
        status = "accepted"
    return OperationCandidateReview(candidate.fingerprint, status, tuple(reasons), duplicates)
