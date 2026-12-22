"""Host-approved semantic bindings. Only the host holds executable factories."""

from dataclasses import dataclass, field
from typing import Callable

from ...theory import Field, Principle
from ..contracts import Exportable, Rule, fingerprint, name, names
from .operation_candidates import OperationCandidate, validate_shape


@dataclass(frozen=True)
class OperationBinding(Exportable):
    """Order, units, scope and the full principle are part of the approval."""

    principle: Principle
    template: str
    inputs: tuple[tuple[str, Field], ...]
    output: Field
    factory: Callable[[OperationCandidate], Rule] = field(repr=False, metadata={"private": True})

    def __post_init__(self):
        if not isinstance(self.principle, Principle) or not callable(self.factory):
            raise TypeError("a binding needs a principle and a local factory")
        if not isinstance(self.output, Field) or not isinstance(self.inputs, tuple) or not all(
                isinstance(pair, tuple) and len(pair) == 2 and isinstance(pair[1], Field)
                for pair in self.inputs):
            raise TypeError("bindings require ordered (key, Field) inputs and a Field output")
        if self.output.role in names(self.keys):
            raise ValueError("an operation cannot produce its own input")
        if any(slot.scope != self.output.scope for _, slot in self.inputs):
            raise ValueError("operation fields must share a scope")
        validate_shape(self.template, self.slots, (self.output.role, self.output.unit))

    @property
    def keys(self):
        return tuple(key for key, _ in self.inputs)

    @property
    def slots(self):
        return tuple((slot.role, slot.unit) for _, slot in self.inputs)

    def matches(self, proposal):
        return (self.principle == proposal.principle and self.template == proposal.template
                and self.keys == proposal.input_keys and self.slots == proposal.inputs
                and (self.output.role, self.output.unit) == proposal.output
                and self.output.scope == proposal.input_scope == proposal.output_scope)


@dataclass(frozen=True)
class OperationCatalog(Exportable):
    """Versioned host policy, never loaded from an incoming proposal or bundle."""

    version: str
    bindings: tuple[OperationBinding, ...]

    def __post_init__(self):
        name(self.version)
        ordered = tuple(self.bindings)
        if not all(isinstance(entry, OperationBinding) for entry in ordered):
            raise TypeError("catalog requires OperationBinding entries")
        principles, identities, fields = {}, set(), {}
        for entry in ordered:
            p = entry.principle
            if principles.setdefault(p.key, p) != p:
                raise ValueError("conflicting definitions of a principle")
            for key, slot in (*entry.inputs, (entry.output.role, entry.output)):
                if fields.setdefault(key, slot) != slot:
                    raise ValueError("conflicting field definitions in the catalog")
            identity = fingerprint(entry)
            if identity in identities:
                raise ValueError("duplicate operation binding")
            identities.add(identity)
        object.__setattr__(self, "bindings", tuple(sorted(ordered, key=fingerprint)))

    @property
    def fingerprint(self):
        return fingerprint(self)

    def resolve(self, proposal, domain):
        """Check semantic registration before calling any factory."""
        if proposal.catalog_fingerprint not in (None, self.fingerprint):
            raise ValueError("candidate belongs to a different catalog")
        entry = next((b for b in self.bindings if b.matches(proposal)), None)
        if entry is None:
            raise ValueError("operation is not registered in this catalog")
        # Typed domains and previously activated rules may already define
        # the slots. A catalog cannot silently relabel them.
        known = {}
        if domain.domain is not None:
            known.update(domain.domain.fields)
            known.update(domain.domain.targets)
        for rule in domain.rules.values():
            if rule.principle.key == entry.principle.key and rule.principle != entry.principle:
                raise ValueError("principle differs from parent definition")
            if rule.field is not None and known.setdefault(rule.output, rule.field) != rule.field:
                raise ValueError("ambiguous field in parent domain")
            if (rule.operator == entry.template and rule.inputs == entry.keys
                    and rule.output == entry.output.role and rule.principle == entry.principle):
                raise ValueError("operation already active in parent domain")
        for key, slot in (*entry.inputs, (entry.output.role, entry.output)):
            if key in known and known[key] != slot:
                raise ValueError("binding differs from parent field")
        if not domain.dimensions.issuperset(entry.keys):
            raise ValueError("unavailable input in parent domain")
        return entry
