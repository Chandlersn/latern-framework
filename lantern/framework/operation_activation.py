"""Versioned activation of validated operation candidates.

Only a validated, independently checked candidate may be activated. The
executable callbacks come from a trusted caller-supplied factory, never from
the candidate itself. Activation creates a new immutable domain version; prior
versions stay resolvable. Withdrawal records a new generation and keeps the
candidate and its refusal history for audit.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace

from .contracts import Exportable, Rule, Task, fingerprint, name, same, scalar
from .agent_contracts import RuleSpec
from .dynamic_modules import DynamicRuleCatalog
from .engine import Lantern
from .operation_candidates import OperationCandidate, review_candidate
from .operation_triggers import grade_candidate


@dataclass(frozen=True)
class ActivationRecord(Exportable):
    """One immutable activation or withdrawal event."""

    version: str
    parent: str | None
    candidate_fingerprint: str
    status: str
    generation: int
    reason: str = ""
    owner: str | None = None
    trial_digest: str | None = None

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
        self._approvals = {}
        self._trials = []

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

    def active_domain(self, version):
        """Resolve a version for new work. resolve() also permits historical replay."""
        if self.status_of(version) != "active":
            raise ValueError("withdrawn domain is replay-only")
        return self.resolve(version)

    def _parent(self, parent):
        return self.base_app if parent is None else self.active_domain(parent)

    @staticmethod
    def _compile(base, candidate, rule, version):
        if not isinstance(rule, Rule):
            raise TypeError("rule_factory must return a Rule")
        if (rule.key != candidate.key or rule.principle != candidate.principle
                or rule.inputs != candidate.input_keys or rule.operator != candidate.template
                or rule.output != candidate.output[0] or rule.field is None
                or (rule.field.role, rule.field.unit) != candidate.output
                or rule.field.scope != candidate.output_scope):
            raise ValueError("compiled rule differs from candidate binding")
        catalog = DynamicRuleCatalog()
        for registered in base.rules.values():
            catalog.register(registered)
        spec = RuleSpec.from_rule(rule, version=version, source=candidate.principle.source)
        catalog.register(rule, spec=spec, owner=version)
        app = Lantern(tuple(base.axes.values()), catalog.describe(), version=version)
        app.domain = base.domain
        app.dimensions = app.dimensions.union(base.dimensions)
        app.gaps = tuple(g for g in base.gaps if g.goal != rule.output)
        return app

    def trial(self, candidate, rule_factory, samples, *, parent=None):
        """Test a trusted binding on fit and validation rows, without a test-label channel.

        samples maps each PartitionIdentity to {sample_id: (axis_facts, expected)}.
        New outputs have no baseline answer. For existing outputs a gain may
        never hide the loss of an already correct answer.
        """
        if (not isinstance(candidate, OperationCandidate)
                or candidate.status not in ("proposed", "dormant")
                or review_candidate(candidate).status != "accepted"):
            raise ValueError("trial requires an eligible proposal")
        if (len(candidate.partitions) != 2 or not isinstance(samples, Mapping)
                or set(samples) != set(candidate.partitions)):
            raise ValueError("trial requires exactly the bound fit and validation partitions")
        base = self._parent(parent)
        candidate = replace(candidate, status="proposed", rejected_reason=None)
        approval_key = (base.version, candidate.fingerprint)
        self._approvals.pop(approval_key, None)
        rule = rule_factory(candidate)
        app = self._compile(base, candidate, rule, "trial-" + candidate.fingerprint)
        goal = rule.output
        seen, gains, results = set(), [], []
        consistent = True
        for partition in candidate.partitions:
            rows = samples[partition]
            if not isinstance(rows, Mapping) or not rows or not seen.isdisjoint(rows):
                raise ValueError("trial needs nonempty disjoint sample ids")
            seen.update(rows)
            gain = 0
            for key in sorted(rows):
                facts, expected = rows[key]
                scalar(expected)
                task = Task(name(key), (goal,), revision=partition.version)
                before = base.run(task, facts) if goal in base.dimensions else None
                after = app.run(task, facts)
                was_correct = before is not None and same(before.answers.get(goal), expected)
                correct = after.status == "resolved" and same(after.answers.get(goal), expected)
                used = any(rule.key in path.route.rules for audit in after.audit
                           for path in audit.paths if path.status == "supported")
                if ((was_correct or used) and not correct) or after.status == "conflict":
                    consistent = False
                gain += int(correct and used and not was_correct)
                results.append(fingerprint((partition, key, facts, expected, before, after)))
            gains.append(gain)
        graded = grade_candidate(candidate, fit_gain=gains[0], validation_gain=gains[1],
                                 direction_consistent=consistent)
        digest = fingerprint((base.version, graded.fingerprint, results))
        self._trials.append((graded, digest))
        if graded.status == "validated":
            self._approvals[approval_key] = (graded, rule_factory, rule, digest)
        return graded

    @property
    def trials(self):
        return tuple(self._trials)

    def activate(self, candidate, rule_factory, *, version, owner=None, parent=None):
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
        base = self._parent(parent)
        key = (base.version, replace(candidate, status="proposed", rejected_reason=None).fingerprint)
        approval = self._approvals.get(key)
        if not approval or approval[0] is not candidate or approval[1] is not rule_factory:
            raise ValueError("activation requires a matching local trial")
        _, _, rule, digest = approval
        new_app = self._compile(base, candidate, rule, version)
        del self._approvals[key]
        self._generation += 1
        self._versions[version] = new_app
        self._candidates[version] = candidate
        record = ActivationRecord(version, base.version, candidate.fingerprint,
                                  "active", self._generation, owner=owner, trial_digest=digest)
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
            return next(r for r in reversed(self._records) if r.version == version)
        parent = next((r.parent for r in self._records
                       if r.version == version and r.status == "active"), None)
        self._generation += 1
        record = ActivationRecord(version, parent,
                                  self.candidate(version).fingerprint,
                                  "withdrawn", self._generation, reason)
        self._records.append(record)
        for child in tuple(self._records):
            if child.parent == version and self.status_of(child.version) == "active":
                self.withdraw(child.version, reason="parent_withdrawn")
        return record

    def export_bundle(self):
        return {"base": self.base_app.version, "records": list(self.describe()),
                "candidates": {k: v.to_dict() for k, v in self._candidates.items()}}

    @classmethod
    def restore_bundle(cls, base, bundle, registry):
        """Re-run each activation against a local registry of proposals, factories and rows."""
        manager = cls(base)
        if bundle["base"] != base.version:
            raise ValueError("activation base version mismatch")
        for raw in bundle["records"]:
            event = ActivationRecord(**raw)
            if event.status == "withdrawn":
                manager.withdraw(event.version, reason=event.reason)
            else:
                proposal, factory, samples = registry[event.version]
                validated = manager.trial(proposal, factory, samples, parent=event.parent)
                manager.activate(validated, factory, version=event.version,
                                 owner=event.owner, parent=event.parent)
        if fingerprint(manager.export_bundle()) != fingerprint(bundle):
            raise ValueError("activation replay differs from the supplied bundle")
        return manager

    def describe(self):
        """Public, callback-free activation state for exports and events."""
        return tuple(r.to_dict() for r in self._records)
