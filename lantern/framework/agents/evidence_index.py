"""Deterministic cross-task indexing for public projection evidence."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from collections.abc import Mapping

from .agent_contracts import DerivedClaim, EvidenceRecord
from ..contracts import Exportable, fingerprint, frozen, name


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


def _reported(claim):
    if claim.status == "verified":
        return replace(claim, status="candidate", reason="source_reported_verified")
    return claim


@dataclass(frozen=True)
class EvidenceIndex(Exportable):
    """A replay-safe index of evidence descriptions and derived claims.

    The index is immutable.  ``merge`` returns a new index, accepts an
    identical record idempotently, and rejects a reused id with different
    content.  Raw material and executable readers remain outside this object.
    """

    evidence: tuple[EvidenceRecord, ...] = field(default=())
    claims: tuple[DerivedClaim, ...] = field(default=())
    projection_digests: Mapping = field(default_factory=dict, metadata={"optional": True})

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
        if not isinstance(self.projection_digests, Mapping):
            raise TypeError("projection digests must be a mapping")
        object.__setattr__(self, "projection_digests", frozen({
            name(key): name(value) for key, value in self.projection_digests.items()
        }))

    @property
    def source_count(self):
        """Distinct declared origins, not a claim of statistical independence."""
        return len({r.source_id for r in self.evidence
                    if r.source_id and r.status == "known" and r.lifecycle == "valid"})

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
        return EvidenceIndex(merged_evidence, merged_claims, self.projection_digests)

    def merge_state(self, state):
        """Index the public evidence and claims from an ``AgentState``."""
        from .agent_contracts import AgentState

        if not isinstance(state, AgentState):
            raise TypeError("state must be an AgentState")
        digests = dict(self.projection_digests)
        for event in state.events:
            if event.kind != "projection_completed" or "projection_id" not in event.payload:
                continue
            key = event.payload["projection_id"]
            digest = fingerprint(event.payload)
            if digests.setdefault(key, digest) != digest:
                raise ValueError("conflicting projection id")
        # A caller can rebuild every public digest. Indexing offers no local
        # validation of the source material, even for a self-consistent event.
        reported = tuple(_reported(c) for c in state.claims)
        merged = self.merge(state.evidence, reported)
        return replace(merged, projection_digests=digests)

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
        if not isinstance(payload, Mapping) or set(payload).difference(
                {"projection_digests"}) != {"evidence", "claims"}:
            raise ValueError("evidence index payload has an unexpected shape")
        evidence = _sequence(payload["evidence"], "evidence")
        claims = _sequence(payload["claims"], "claims")
        try:
            evidence = tuple(EvidenceRecord(**item) for item in evidence)
            claims = tuple(_reported(DerivedClaim(**item)) for item in claims)
        except (TypeError, ValueError) as error:
            raise ValueError("evidence index payload is invalid") from error
        return cls(evidence, claims, payload.get("projection_digests", {}))
