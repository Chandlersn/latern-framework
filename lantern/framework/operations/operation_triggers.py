"""Derive grounded operation candidates only from recorded structural gaps.

A candidate operation is never invented from field names or training
correlation. It must be triggered by a gap that the runtime actually observed,
drawn from an approved template and a registered principle, then graded by
independent evidence. Rejected candidates remain as refutable records.
"""

from dataclasses import dataclass, field
from math import isfinite

from ...theory import Field, Principle
from ..contracts import Exportable, PartitionIdentity, fingerprint, name, names
from .operation_candidates import APPROVED_TEMPLATES, OperationCandidate, output_unit, review_candidate
from .operation_catalog import OperationCatalog

# Each gap kind permits only the templates that can address it. A gap never
# grants permission to use an unrelated operator.
TRIGGER_TEMPLATES = {
    "projection_collision": ("ratio", "difference"),
    "shared_premise": ("order", "before"),
    "read_saturated": ("product", "ratio"),
    "high_order_silence": ("product",),
    "validation_conflict": ("cut", "difference"),
}

_TRIGGER_KINDS = tuple(TRIGGER_TEMPLATES)


@dataclass(frozen=True)
class OperationTrigger(Exportable):
    """A recorded structural gap that may justify a new operation."""

    kind: str
    goal: str
    evidence_ref: str
    slots: tuple[Field, ...] = ()

    def __post_init__(self):
        if self.kind not in _TRIGGER_KINDS:
            raise ValueError("unknown operation trigger kind")
        name(self.goal)
        name(self.evidence_ref)
        if not isinstance(self.slots, tuple) or any(not isinstance(f, Field) for f in self.slots):
            raise ValueError("trigger slots must be Field values")

    @property
    def fingerprint(self):
        return fingerprint(self)


@dataclass(frozen=True)
class TriggeredCandidate(Exportable):
    """A candidate bound to the gap that produced it."""

    candidate: OperationCandidate
    trigger: OperationTrigger
    accepted: bool
    reason: str = field(default="", metadata={"optional": True})

    def __post_init__(self):
        if not isinstance(self.candidate, OperationCandidate):
            raise TypeError("candidate must be an OperationCandidate")
        if not isinstance(self.trigger, OperationTrigger):
            raise TypeError("trigger must be an OperationTrigger")
        if type(self.accepted) is not bool:
            raise TypeError("accepted must be a boolean")
        if not isinstance(self.reason, str):
            raise TypeError("reason must be text")

    @property
    def fingerprint(self):
        return fingerprint(self)


def triggers_from_findings(findings):
    """Map reflection/contrast findings to the narrow set of gap kinds."""
    mapping = {
        "shared_inputs": "shared_premise",
        "shared_principle": "shared_premise",
        "projection_collision": "projection_collision",
        "read_saturated": "read_saturated",
        "high_order_silence": "high_order_silence",
    }
    out = []
    for item in findings:
        kind = mapping.get(getattr(item, "reason", None))
        if kind is None:
            continue
        goal = name(getattr(item, "goal", ""))
        slots = tuple(getattr(item, "fields", ()) or ())
        evidence = f"{kind}:{goal}:" + fingerprint((
            item.reason, slots, getattr(item, "gaps", ()), getattr(item, "shared", ()),
            getattr(item, "evidence_ref", None)))
        out.append(OperationTrigger(kind, goal, evidence, slots))
    return tuple(out)


def triggers_from_reduction(reduction):
    """A validation conflict is a concrete trigger for a new cut."""
    if reduction is None or not getattr(reduction, "validation_conflicts", ()):
        return ()
    goal = getattr(reduction, "objective", "sign")
    identity = getattr(reduction, "fingerprint", None) or fingerprint((goal, reduction.validation_conflicts))
    evidence = "validation_conflict:" + identity + ":" + ",".join(
        str(i) for i in reduction.validation_conflicts)
    return (OperationTrigger("validation_conflict", goal, evidence),)


def _pairs(fields):
    """Group same-scope fields by their approved template slot types."""
    by_scope = {}
    for key, value in sorted(fields.items()):
        if not isinstance(value, Field):
            continue
        by_scope.setdefault(value.scope, {}).setdefault((value.role, value.unit), []).append(key)
    return by_scope


def _review(proposal, trigger, operators):
    review = review_candidate(proposal, operators)
    accepted = review.status == "accepted"
    reason = "" if accepted else (
        review.status + ":" + ",".join(review.reasons or review.equivalent_operators))
    return TriggeredCandidate(proposal, trigger, accepted, reason)


def _registered(triggers, fields, catalog, partitions, operators):
    catalog_id = catalog.fingerprint
    for trigger in sorted(set(triggers), key=lambda item: item.fingerprint):
        for entry in catalog.bindings:
            if entry.template not in TRIGGER_TEMPLATES[trigger.kind]:
                continue
            if any(fields.get(k) != slot for k, slot in entry.inputs):
                continue
            # Match a subset of slots in declared order, including repeated types.
            slots = iter(slot for _, slot in entry.inputs)
            if not all(required in slots for required in trigger.slots):
                continue
            scope = entry.output.scope
            identity = fingerprint((catalog.version, entry, trigger))
            proposal = OperationCandidate(
                f"{entry.template}:{scope}:{entry.principle.key}:{identity[:16]}",
                entry.template, entry.slots, (entry.output.role, entry.output.unit),
                scope, scope, entry.principle,
                f"trigger {trigger.evidence_ref} via {entry.principle.key}", scope,
                tuple(partitions), input_keys=entry.keys, catalog_fingerprint=catalog_id)
            yield _review(proposal, trigger, operators)


def generate_candidates(triggers, fields, principles, partitions, operators=(), *, bindings=None):
    """Produce candidates only for real gaps, from registered principles.

    No trigger means no candidate. Only approved templates and the supplied
    principle catalog are used. Each candidate is statically reviewed before it
    is returned; a rejected review is retained as a refutable record.
    """
    if not triggers:
        return ()
    if not isinstance(partitions, (tuple, list)) or not partitions:
        raise ValueError("candidate generation needs partition identities")
    if not all(isinstance(p, PartitionIdentity) for p in partitions):
        raise ValueError("partitions must be PartitionIdentity values")
    if isinstance(principles, OperationCatalog):
        if bindings is not None:
            raise ValueError("cannot override the registered catalog with bindings")
        return tuple(_registered(triggers, fields, principles, partitions, tuple(operators)))
    if not isinstance(principles, (tuple, list)) or not principles:
        raise ValueError("candidate generation needs a principle catalog")
    if not all(isinstance(p, Principle) for p in principles):
        raise ValueError("principle catalog must contain Principle values")
    scopes = _pairs(fields)
    out = []
    seen = set()
    for trigger in sorted(triggers, key=lambda item: item.fingerprint):
        for template in TRIGGER_TEMPLATES[trigger.kind]:
            if template not in APPROVED_TEMPLATES:
                continue
            two_input = template in ("ratio", "difference", "product", "order", "before")
            for principle in sorted(principles, key=lambda p: p.key):
                if bindings is not None and template not in bindings.get(principle.key, ()):
                    continue
                for scope, pools in scopes.items():
                    required = tuple((slot.role, slot.unit) for slot in trigger.slots)
                    if any(slot.scope != scope for slot in trigger.slots):
                        continue
                    if any(slot not in pools for slot in required):
                        continue
                    if len(set(required)) != len(required):
                        continue
                    slot_types = tuple(dict.fromkeys((*required, *pools)))
                    if len(required) > (2 if two_input else 1):
                        continue
                    if len(slot_types) < (2 if two_input else 1):
                        continue
                    if two_input:
                        # Ratio and difference require the same unit; order and
                        # before also need distinct roles. Only take pairs the
                        # OperationCandidate static gate would accept.
                        input_slots = []
                        for i, first in enumerate(slot_types):
                            for second in slot_types[i+1:]:
                                if not set(required).issubset((first, second)):
                                    continue
                                if template != "product" and first[1] != second[1]:
                                    continue
                                if template in ("order", "before") and first[0] == second[0]:
                                    continue
                                input_slots.append((first, second))
                        if not input_slots:
                            continue
                        chosen_slots = input_slots[0]
                    else:
                        chosen_slots = (slot_types[0],)
                    keys = tuple(pools[slot][0] for slot in chosen_slots)
                    base = (template, scope, principle.key, chosen_slots, trigger.fingerprint)
                    if base in seen:
                        continue
                    seen.add(base)
                    output = ("candidate_" + template, output_unit(template, chosen_slots))
                    try:
                        candidate = OperationCandidate(
                            key=f"{template}:{scope}:{principle.key}:{fingerprint(base)[:16]}",
                            template=template,
                            inputs=chosen_slots,
                            output=output,
                            input_scope=scope,
                            output_scope=scope,
                            principle=principle,
                            rationale=f"trigger {trigger.evidence_ref} via {principle.key}",
                            source_scope=scope,
                            partitions=tuple(partitions),
                            input_keys=keys,
                        )
                    except (ValueError, TypeError):
                        continue
                    out.append(_review(candidate, trigger, operators))
    return tuple(out)


def grade_candidate(candidate, *, fit_gain=0.0, validation_gain=0.0,
                    test_gain=0.0, direction_consistent=False):
    """Grade a candidate against independent evidence without changing answers.

    Passing all gates yields validated. Any failure keeps it dormant with a
    refutable reason, so a failed candidate is never silently discarded.
    """
    if not isinstance(candidate, OperationCandidate):
        raise TypeError("grade_candidate needs an OperationCandidate")
    if candidate.status in ("rejected", "superseded"):
        return candidate
    if type(direction_consistent) is not bool:
        raise TypeError("direction_consistent must be a boolean")
    if any(type(x) not in (int, float) or not isfinite(x) for x in (fit_gain, validation_gain)):
        raise ValueError("development gains must be finite numbers")
    # test_gain is accepted for compatibility only. Held-out results never
    # influence the development decision or its fingerprint.
    from dataclasses import replace
    gates = (
        fit_gain > 0,
        validation_gain > 0,
        direction_consistent,
    )
    if all(gates):
        status, reason = "validated", None
    else:
        status = "dormant"
        failed = [label for label, ok in zip(
            ("fit", "validation", "direction"), gates) if not ok]
        reason = "failed:" + ",".join(failed)
    return replace(candidate, status=status, rejected_reason=reason)


def benefit_eligible(candidate, *, participated):
    """A validated candidate only counts when it actually took part in a derivation."""
    if not isinstance(candidate, OperationCandidate):
        raise TypeError("benefit_eligible needs an OperationCandidate")
    if type(participated) is not bool:
        raise TypeError("participated must be a boolean")
    return candidate.status == "validated" and participated
