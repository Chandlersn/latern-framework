"""Versioned activation of validated operation candidates.

Only a validated, independently checked candidate may be activated. The
executable callbacks come from a trusted caller-supplied factory, never from
the candidate itself. Activation creates a new immutable domain version; prior
versions stay resolvable. Withdrawal records a new generation and keeps the
candidate and its refusal history for audit.
"""

from dataclasses import dataclass, replace

from ..contracts import Exportable, Rule, fingerprint, name, names
from ..agents.agent_contracts import RuleSpec
from ..agents.dynamic_modules import DynamicRuleCatalog
from ..engine import Lantern
from .operation_candidates import OperationCandidate, review_candidate
from .operation_catalog import OperationCatalog
from .operation_trials import (OperationTrial, check_new_material, evaluate,
                               prepare_rows, series_key)
from ..agents.projection_proof import domain_digest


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

    def __init__(self, base_app, *, catalog=None, protected=()):
        if not isinstance(base_app, Lantern):
            raise TypeError("base_app must be a Lantern")
        if catalog is not None and not isinstance(catalog, OperationCatalog):
            raise TypeError("catalog must be a local OperationCatalog")
        self._catalog = catalog
        self._protected = tuple(sorted(names(protected)))
        if not base_app.dimensions.issuperset(self._protected):
            raise ValueError("protected goals must exist in the base domain")
        self.base_app = base_app
        self._versions = {base_app.version: base_app}
        self._records = []
        self._candidates = {}
        self._generation = 0
        self._approvals = {}
        self._history = []

    @property
    def policy(self):
        return {"base_digest": domain_digest(self.base_app),
                "catalog": self._catalog.fingerprint if self._catalog is not None else None,
                "protected": list(self._protected)}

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
        """Compare before/after on fit and validation rows, never on test labels."""
        if (not isinstance(candidate, OperationCandidate)
                or candidate.status not in ("proposed", "dormant")
                or review_candidate(candidate).status != "accepted"):
            raise ValueError("trial requires an eligible proposal")
        base = self._parent(parent)
        candidate = replace(candidate, status="proposed", rejected_reason=None)
        if candidate.catalog_fingerprint is not None and self._catalog is None:
            raise ValueError("catalog-bound candidate requires its local catalog")
        if self._catalog is not None:
            entry = self._catalog.resolve(candidate, base)
            if entry.factory is not rule_factory:
                raise ValueError("factory differs from the local catalog")
        batches, materials = prepare_rows(candidate, samples, base, self._protected)
        key = series_key(base.version, candidate)
        if self._catalog is not None:
            previous = [t for t in self._history if t.series == key]
            if previous and previous[-1].candidate.status == "dormant":
                check_new_material(previous, candidate, materials)
        # A failed retrial must invalidate approval of the earlier partition,
        # even if the new proposal has a different name or trigger.
        self._approvals.pop(key, None)
        rule = rule_factory(candidate)
        app = self._compile(base, candidate, rule, "trial-" + candidate.fingerprint)
        report = evaluate(base, app, candidate, batches, materials, self._protected, self.policy)
        self._history.append(report)
        if report.candidate.status == "validated":
            self._approvals[key] = (report.candidate, rule_factory, rule, report.digest)
        return report.candidate

    @property
    def trials(self):
        return tuple((report.candidate, report.digest) for report in self._history)

    @property
    def history(self):
        return tuple(self._history)

    @property
    def dormant(self):
        """The latest failure per active parent and semantic operation."""
        latest = {report.series: report for report in self._history}
        return tuple(t for t in latest.values() if t.candidate.status == "dormant"
                     and self.status_of(t.parent) == "active")

    def wake(self, digest, partitions, samples):
        """Retest a specific dormant operation with new host-supplied material."""
        if self._catalog is None:
            raise ValueError("waking requires a trusted local catalog")
        previous = next((t for t in self.dormant if t.digest == digest), None)
        if previous is None:
            raise ValueError("unknown or superseded dormant trial")
        candidate = replace(previous.candidate, partitions=tuple(partitions),
                            status="proposed", rejected_reason=None)
        entry = self._catalog.resolve(candidate, self.active_domain(previous.parent))
        return self.trial(candidate, entry.factory, samples, parent=previous.parent)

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
        key = series_key(base.version, candidate)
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
        history = [t.to_dict() for t in self._history]
        return {"format": "lantern.operations.v2", "base": self.base_app.version,
                "policy": self.policy, "history": history, "history_digest": fingerprint(history),
                "records": list(self.describe()),
                "candidates": {k: v.to_dict() for k, v in self._candidates.items()}}

    @classmethod
    def restore_bundle(cls, base, bundle, registry, *, catalog=None, protected=()):
        """Replay activations from trusted rows. Imported trials never grant approval."""
        manager = cls(base, catalog=catalog, protected=protected)
        if (bundle.get("format") != "lantern.operations.v2" or bundle.get("base") != base.version
                or bundle.get("policy") != manager.policy):
            raise ValueError("operation base, catalog or protection policy mismatch")
        if fingerprint(bundle["history"]) != bundle["history_digest"]:
            raise ValueError("operation trial history mismatch")
        history = [OperationTrial.from_dict(raw) for raw in bundle["history"]]
        validated = {t.digest for t in history if t.candidate.status == "validated"}
        for raw in bundle["records"]:
            event = ActivationRecord(**raw)
            if event.status == "withdrawn":
                manager.withdraw(event.version, reason=event.reason)
            else:
                if event.trial_digest not in validated:
                    raise ValueError("missing validation history for activation")
                proposal, factory, samples = registry[event.version]
                checked = manager.trial(proposal, factory, samples, parent=event.parent)
                if manager.history[-1].digest != event.trial_digest:
                    raise ValueError("local replay differs from the recorded trial")
                manager.activate(checked, factory, version=event.version,
                                 owner=event.owner, parent=event.parent)
        for trial in history:
            parent = manager.resolve(trial.parent)
            if catalog is not None:
                catalog.resolve(trial.candidate, parent)
        manager._history = history
        if fingerprint(manager.export_bundle()) != fingerprint(bundle):
            raise ValueError("activation replay differs from the supplied bundle")
        return manager

    def describe(self):
        """Public, callback-free activation state for exports and events."""
        return tuple(r.to_dict() for r in self._records)
