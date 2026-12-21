"""Versioned activation of validated operation candidates.

Only a validated, independently checked candidate may be activated. The
executable callbacks come from a trusted caller-supplied factory, never from
the candidate itself. Activation creates a new immutable domain version; prior
versions stay resolvable. Withdrawal records a new generation and keeps the
candidate and its refusal history for audit.
"""

from dataclasses import dataclass, replace

from .contracts import Exportable, fingerprint, name
from .engine import Lantern
from .operation_candidates import OperationCandidate


@dataclass(frozen=True)
class ActivationRecord(Exportable):
    """One immutable activation or withdrawal event."""

    version: str
    parent: str | None
    candidate_fingerprint: str
    status: str
    generation: int
    reason: str = ""

    def __post_init__(self):
        name(self.version)
        name(self.status)
        if self.parent is not None:
            name(self.parent)
        if self.status not in ("active", "withdrawn"):
            raise ValueError("unknown activation status")
        if type(self.generation) is not int or self.generation < 1:
            raise ValueError("generation must be a positive integer")
        if not isinstance(self.reason, str):
            raise TypeError("reason must be text")

    @property
    def event_fingerprint(self):
        return fingerprint(self)


class OperationActivationManager:
    """Manage versioned activation of grounded candidates over Lantern apps."""

    def __init__(self, base_app):
        if not isinstance(base_app, Lantern):
            raise TypeError("base_app must be a Lantern")
        self.base_app = base_app
        self._versions = {base_app.version: base_app}
        self._records = []
        self._candidates = {}
        self._generation = 0

    @property
    def generation(self):
        return self._generation

    @property
    def records(self):
        return tuple(self._records)

    def resolve(self, version):
        """Return a domain version. Old versions remain resolvable after withdrawal."""
        name(version)
        try:
            return self._versions[version]
        except KeyError as error:
            raise KeyError("unknown domain version") from error

    def status_of(self, version):
        name(version)
        for record in reversed(self._records):
            if record.version == version:
                return record.status
        if version == self.base_app.version:
            return "active"
        raise KeyError("unknown domain version")

    def candidate(self, version):
        name(version)
        try:
            return self._candidates[version]
        except KeyError as error:
            raise KeyError("no candidate for this version") from error

    def activate(self, candidate, rule_factory, *, version, owner=None):
        """Compile a validated candidate into a new domain version.

        ``rule_factory(candidate)`` must return a Rule. It is the only place
        executable callbacks may enter, and it is supplied by trusted code.
        """
        if not isinstance(candidate, OperationCandidate):
            raise TypeError("candidate must be an OperationCandidate")
        if candidate.status != "validated":
            raise ValueError("only validated candidates can be activated")
        name(version)
        if owner is not None:
            name(owner)
        if version in self._versions:
            raise ValueError("domain version already exists")
        if not callable(rule_factory):
            raise TypeError("rule_factory must be callable")
        rule = rule_factory(candidate)
        from .contracts import Rule
        if not isinstance(rule, Rule):
            raise TypeError("rule_factory must return a Rule")
        if rule.principle.key != candidate.principle.key:
            raise ValueError("compiled rule must keep the candidate principle")
        base = self._versions.get(owner) if owner in self._versions else self.base_app
        rules = tuple(base.rules.values()) + (rule,)
        new_app = Lantern(tuple(base.axes.values()), rules, version=version)
        new_app.domain = getattr(base, "domain", None)
        self._generation += 1
        self._versions[version] = new_app
        self._candidates[version] = candidate
        record = ActivationRecord(version, base.version, candidate.fingerprint,
                                  "active", self._generation)
        self._records.append(record)
        return new_app

    def withdraw(self, version, *, reason):
        """Mark a version withdrawn. The version stays resolvable for replay."""
        name(version)
        name(reason)
        if version not in self._versions:
            raise KeyError("unknown domain version")
        if version == self.base_app.version:
            raise ValueError("the base version cannot be withdrawn")
        if self.status_of(version) == "withdrawn":
            return self._records[-1]
        parent = next((r.parent for r in self._records
                       if r.version == version and r.status == "active"), None)
        self._generation += 1
        record = ActivationRecord(version, parent,
                                  self.candidate(version).fingerprint,
                                  "withdrawn", self._generation, reason)
        self._records.append(record)
        return record

    def describe(self):
        """Public, callback-free activation state for exports and events."""
        return tuple(r.to_dict() for r in self._records)
