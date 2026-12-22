"""Paired development trials and callback-free counterexample history."""

from collections.abc import Mapping
from dataclasses import dataclass, replace

from ..contracts import Exportable, Task, fingerprint, name, same, scalar
from ..engine import _dependencies
from .operation_candidates import OperationCandidate
from .operation_triggers import grade_candidate
from ..agents.projection_proof import domain_digest


@dataclass(frozen=True)
class TrialIssue(Exportable):
    partition: str
    goal: str
    reason: str
    sample_ref: str | None = None


def series_key(parent, proposal):
    """A fresh partition, trigger ID or proposal name does not erase a previous failure."""
    return fingerprint((parent, proposal.signature, proposal.principle, proposal.input_keys))


@dataclass(frozen=True)
class OperationTrial(Exportable):
    parent: str
    candidate: OperationCandidate
    materials: tuple[tuple[str, ...], tuple[str, ...]]
    gains: tuple[int, int]
    issues: tuple[TrialIssue, ...]
    outcome_digest: str

    @property
    def series(self):
        return series_key(self.parent, self.candidate)

    @property
    def digest(self):
        return fingerprint(self)

    @classmethod
    def from_dict(cls, raw):
        result = cls(name(raw["parent"]), OperationCandidate.from_dict(raw["candidate"]),
                     tuple(tuple(batch) for batch in raw["materials"]), tuple(raw["gains"]),
                     tuple(TrialIssue(**i) for i in raw["issues"]), name(raw["outcome_digest"]))
        if (result.candidate.status not in ("validated", "dormant")
                or len(result.materials) != 2 or len(result.gains) != 2
                or any(type(g) is not int or g < 0 for g in result.gains)
                or any(not batch or any(not isinstance(m, str) or len(m) != 64 for m in batch)
                       for batch in result.materials)
                or len(result.candidate.partitions) != 2):
            raise ValueError("invalid trial history")
        return result


def prepare_rows(proposal, samples, base, protected):
    """Snapshot both partitions before any host callback sees a row."""
    if (len(proposal.partitions) != 2 or not isinstance(samples, Mapping)
            or set(samples) != set(proposal.partitions)):
        raise ValueError("trial requires exactly the bound fit and validation partitions")
    batches, materials, seen = [], [], set()
    targets = (*proposal.input_keys, proposal.output[0], *protected)
    relevant = _dependencies(targets, (), base.rules.values())
    for partition in proposal.partitions:
        rows = samples[partition]
        if not isinstance(rows, Mapping) or not rows or not seen.isdisjoint(rows):
            raise ValueError("trial needs nonempty disjoint sample ids")
        seen.update(rows)
        batch = []
        for key in sorted(rows):
            facts, expected = rows[key]
            if not isinstance(facts, Mapping):
                raise TypeError("trial facts must be a mapping")
            snapshot = {name(k): scalar(v) if v is not None else None for k, v in facts.items()}
            batch.append((name(key), snapshot, scalar(expected)))
        batches.append(batch)
        # Renaming samples, reordering rows or duplicating an example is not new material.
        materials.append(tuple(sorted({
            fingerprint(({k: v for k, v in facts.items() if k in relevant and v is not None}, y))
            for _, facts, y in batch})))
    return batches, tuple(materials)


def check_new_material(history, candidate, materials):
    """Dropping a counterexample, renaming it or swapping splits cannot wake a trial."""
    previous = history[-1]
    seen = {ref for t in history for batch in t.materials for ref in batch}
    failed = {issue.partition for issue in previous.issues}
    changed = set()
    for i, label in enumerate(("fit", "validation")):
        if previous.materials[i] == materials[i]:
            continue
        if (not set(materials[i]).difference(seen)
                or any(t.candidate.partitions[i] == candidate.partitions[i] for t in history)):
            raise ValueError("waking requires new material and updated partition identities")
        changed.add(label)
    if not changed.intersection(failed):
        raise ValueError("new evidence must address a failed partition")


def evaluate(base, app, candidate, batches, materials, protected, policy):
    """Evaluate the proposed answer and each protected goal on the same observations."""
    goal = candidate.output[0]
    gains, outcomes, issues = [], [], []
    consistent = True
    regression = False
    for label, partition, batch in zip(("fit", "validation"), candidate.partitions, batches):
        gain = 0
        covered = set()
        for key, facts, expected in batch:
            ref = fingerprint((partition, key, facts, expected))
            for target in dict.fromkeys((goal, *protected)):
                task = Task(key, (target,), revision=partition.version)
                before = base.run(task, facts) if target in base.dimensions else None
                after = app.run(task, facts)
                outcomes.append(fingerprint((ref, target, before, after)))
                if target in protected and before.status == "resolved":
                    covered.add(target)
                    if (after.status != "resolved"
                            or not same(before.answers[target], after.answers[target])
                            or (before.audit[0].disjoint and not after.audit[0].disjoint)):
                        regression = True
                        issues.append(TrialIssue(label, target, "protected_regression", ref))
                if target != goal:
                    continue
                was_correct = before is not None and same(before.answers.get(goal), expected)
                correct = after.status == "resolved" and same(after.answers.get(goal), expected)
                used = any(candidate.key in path.route.rules for audit in after.audit
                           for path in audit.paths if path.status == "supported")
                if ((was_correct or used) and not correct) or after.status == "conflict":
                    consistent = False
                    reason = "conflict" if after.status == "conflict" else "incorrect"
                    issues.append(TrialIssue(label, goal, reason, ref))
                elif not correct:
                    issues.append(TrialIssue(label, goal, after.status, ref))
                gain += int(correct and used and not was_correct)
        for missing in sorted(set(protected) - covered):
            regression = True
            issues.append(TrialIssue(label, missing, "protected_uncovered"))
        if not gain:
            issues.append(TrialIssue(label, goal, "no_gain"))
        gains.append(gain)
    graded = grade_candidate(candidate, fit_gain=gains[0], validation_gain=gains[1],
                             direction_consistent=consistent)
    if regression:
        reason = (graded.rejected_reason + "," if graded.rejected_reason else "failed:") + "protected"
        graded = replace(graded, status="dormant", rejected_reason=reason)
    digest = fingerprint((domain_digest(base), domain_digest(app), policy, outcomes))
    return OperationTrial(base.version, graded, materials, tuple(gains), tuple(issues), digest)
