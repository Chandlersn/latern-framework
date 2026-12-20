"""Deterministic cross-task indexing for public projection evidence."""

from __future__ import annotations

from dataclasses import dataclass, field
from collections.abc import Mapping

from .agent_contracts import DerivedClaim, EvidenceRecord
from .contracts import Exportable, fingerprint, name


def _sequence(value, label):
    if not isinstance(value, (tuple, list)):
        raise TypeError(f"{label} must be a sequence")
    return tuple(value)


def _unique(records, key, label):
    seen = {}
    for record in records:
        identifier = getattr(record, key)
        previous = seen.get(identifier)
        if previous is not None:
            raise ValueError(f"{label} ids must be unique")
        seen[identifier] = record
    return seen


def _merge(current, incoming, expected, key, label):
    merged = list(current)
    by_id = {getattr(item, key): item for item in current}
    for item in incoming:
        if not isinstance(item, expected):
            raise TypeError(f"{label} must contain {expected.__name__} values")
        identifier = getattr(item, key)
        previous = by_id.get(identifier)
        if previous is not None:
            if previous.fingerprint != item.fingerprint:
                raise ValueError(f"conflicting {label} id")
            continue
        by_id[identifier] = item
        merged.append(item)
    return tuple(merged)


@dataclass(frozen=True)
class EvidenceIndex(Exportable):
    """A replay-safe index of evidence descriptions and derived claims.

    The index is immutable.  ``merge`` returns a new index, accepts an
    identical record idempotently, and rejects a reused id with different
    content.  Raw material and executable readers remain outside this object.
    """

    evidence: tuple[EvidenceRecord, ...] = field(default=())
    claims: tuple[DerivedClaim, ...] = field(default=())

    def __post_init__(self):
        evidence = _sequence(self.evidence, "evidence")
        claims = _sequence(self.claims, "claims")
        if any(not isinstance(item, EvidenceRecord) for item in evidence):
            raise TypeError("evidence must contain EvidenceRecord values")
        if any(not isinstance(item, DerivedClaim) for item in claims):
            raise TypeError("claims must contain DerivedClaim values")
        evidence = tuple(sorted(evidence, key=lambda item: item.evidence_id))
        claims = tuple(sorted(claims, key=lambda item: item.claim_id))
        evidence_by_id = _unique(evidence, "evidence_id", "evidence")
        _unique(claims, "claim_id", "claim")
        if any(ref not in evidence_by_id
               for claim in claims for ref in claim.evidence_refs):
            raise ValueError("claim references unknown evidence")
        object.__setattr__(self, "evidence", evidence)
        object.__setattr__(self, "claims", claims)

    @property
    def fingerprint(self):
        return fingerprint(self)

    def merge(self, evidence=(), claims=()):
        """Return an index containing new records and claims.

        Replaying the same projection is idempotent.  A different payload
        under an existing identity is rejected instead of silently replacing
        the evidence that supports a result.
        """
        evidence = _sequence(evidence, "evidence")
        claims = _sequence(claims, "claims")
        merged_evidence = _merge(self.evidence, evidence, EvidenceRecord,
                                 "evidence_id", "evidence")
        merged_claims = _merge(self.claims, claims, DerivedClaim,
                               "claim_id", "claim")
        return EvidenceIndex(merged_evidence, merged_claims)

    def merge_state(self, state):
        """Index the public evidence and claims from an ``AgentState``."""
        from .agent_contracts import AgentState

        if not isinstance(state, AgentState):
            raise TypeError("state must be an AgentState")
        return self.merge(state.evidence, state.claims)

    def find_evidence(self, *, task_id=None, subject=None, revision=None,
                      axis=None, status=None, lifecycle=None,
                      source_scope=None, projection_id=None):
        """Find evidence by identity or lifecycle fields in stable order."""
        filters = {
            "task_id": task_id, "subject": subject, "revision": revision,
            "axis": axis, "status": status, "lifecycle": lifecycle,
            "source_scope": source_scope, "projection_id": projection_id,
        }
        for value in filters.values():
            if value is not None:
                name(value)
        return tuple(sorted(
            (record for record in self.evidence
             if all(value is None or getattr(record, key) == value
                    for key, value in filters.items())),
            key=lambda record: (record.subject, record.revision, record.axis,
                                record.evidence_id),
        ))

    def find_claims(self, *, task_id=None, subject=None, revision=None,
                    projection_id=None, key=None, status=None,
                    source_scope=None):
        """Find derived claims by provenance and verification state."""
        filters = {
            "task_id": task_id, "subject": subject, "revision": revision,
            "projection_id": projection_id, "key": key, "status": status,
            "source_scope": source_scope,
        }
        for value in filters.values():
            if value is not None:
                name(value)
        return tuple(sorted(
            (claim for claim in self.claims
             if all(value is None or getattr(claim, field) == value
                    for field, value in filters.items())),
            key=lambda claim: (claim.subject, claim.revision, claim.key,
                               claim.claim_id),
        ))

    @classmethod
    def from_dict(cls, payload):
        """Restore an index from its JSON-compatible public representation."""
        if not isinstance(payload, Mapping) or set(payload) != {"evidence", "claims"}:
            raise ValueError("evidence index payload has an unexpected shape")
        evidence = _sequence(payload["evidence"], "evidence")
        claims = _sequence(payload["claims"], "claims")
        try:
            evidence = tuple(EvidenceRecord(**item) for item in evidence)
            claims = tuple(DerivedClaim(**item) for item in claims)
        except (TypeError, ValueError) as error:
            raise ValueError("evidence index payload is invalid") from error
        return cls(evidence, claims)
