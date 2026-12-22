"""Second projection over locally checked observations from separate roles."""

from collections import defaultdict, deque
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import replace

from ..contracts import Limits, Observation, fingerprint, names, same, source_roots
from .coordination import _context, _proposals
from ..engine import _Execution
from .projection_proof import domain_digest, source_id


def _direct_record(event, claim, records):
    """Do not promote a rule output, seed or unbound axis to a new observation."""
    if claim.status != "verified":
        return None
    for path in event["provenance"]["paths"][claim.key]:
        refs = path["evidence_refs"]
        if len(refs) == 1 and not path["rule_refs"] and not path["seeds"]:
            item = records[refs[0]]
            if item.axis == claim.key and same(item.value, claim.value):
                return item
    return None


def _rule_conflicts(result, inputs):
    """Preserve both values and the dependency chain when local rules disagree."""
    if not result.conflict:
        return {}
    derivations = defaultdict(list)
    for cycle in result.cycles:
        for review in cycle.reviews:
            if review.status == "accepted":
                derivations[review.output].append({
                    "rule": review.proposal.rule, "inputs": list(review.inputs),
                    "value": review.candidate,
                })
    pending, trace = list(result.conflict), {}
    while pending:
        key = pending.pop()
        if key in trace:
            continue
        trace[key] = {"rules": derivations[key], "observations": inputs.get(key, [])}
        for step in derivations[key]:
            pending.extend(step["inputs"])
    return {"outputs": list(result.conflict), "trace": trace}


class ReprojectionSession:
    """One in-process batch. Only host readers can supply values to the final run.

    Pausing retains a private cursor and checked inputs. No conclusion is
    published until competing submissions have been processed. The budget is
    for rechecks, independent of the costs reported by the originating roles.
    """

    def __init__(self, agent, task, domain, bundles, *, readers, material_version=None,
                 withdrawn=(), limits=Limits()):
        self._scope, self._budget = _context(agent, task, domain, readers, material_version, limits)
        self._task, self._domain, self._limits = task, domain, limits
        self._readers = dict(readers)
        self._plan = domain.plan(task, limits=limits)
        self._blocked = set(names(withdrawn))
        self._rejected = set()
        self._inputs = defaultdict(list)
        self._disputed = defaultdict(list)
        self._spent = self._reads = 0
        self._unfinished = set()
        self._report = None
        self._pending = deque(self._schedule(bundles)) if self._plan.complete else deque()

    def _schedule(self, bundles):
        eligible = {key for route in self._plan.routes for key in route.observations}
        digest = domain_digest(self._domain)
        pending = defaultdict(list)
        for event, claim, records in _proposals(bundles, self._scope, self._rejected):
            actor = event["provenance"]["identity"]["actor_id"]
            axis = claim.key
            item = _direct_record(event, claim, records)
            definitions = event.get("axis_digests", {})
            if item is None or axis not in eligible:
                reason = "ineligible_input"
            elif event.get("domain_digest") != digest and (
                    not isinstance(definitions, Mapping)
                    or definitions.get(axis) != fingerprint(self._domain.axes[axis])):
                reason = "axis_mismatch"
            elif actor not in self._readers:
                reason = "no_local_reader"
            elif not self._blocked.isdisjoint((item.evidence_id, item.source_id, claim.claim_id)):
                reason = "withdrawn"
            else:
                roots = self._task.origins.get(item.source, (item.source,))
                if self._blocked.isdisjoint(source_id(self._scope, root) for root in roots):
                    pending[axis, actor].append((claim.claim_id, item))
                    continue
                reason = "withdrawn"
            self._rejected.add((claim.claim_id, reason))
        return sorted(pending.items())

    def _verify(self, axis, actor, batch):
        spec = self._domain.axes[axis]
        if self._budget is not None and self._spent + spec.cost > self._budget:
            self._unfinished.add(axis)
            self._rejected.update((cid, "budget_exhausted") for cid, _ in batch)
            return
        self._spent += spec.cost
        self._reads += 1
        try:
            obs = self._readers[actor](self._task, spec)
        except Exception:
            self._rejected.update((cid, "verification_failed") for cid, _ in batch)
            return
        for cid, record in batch:
            if isinstance(obs, Observation) and obs.status == "conflict":
                self._disputed[axis].append({
                    "actor_id": actor, "claim_id": cid, "evidence_id": record.evidence_id,
                    "status": "conflict", "source": obs.source,
                })
                self._rejected.add((cid, "observation_conflict"))
                continue
            if (not isinstance(obs, Observation) or obs.status != "known"
                    or obs.source != record.source or not same(obs.value, record.value)):
                self._rejected.add((cid, "unconfirmed"))
                continue
            self._inputs[axis].append({
                "actor_id": actor, "claim_id": cid, "evidence_id": record.evidence_id,
                "value": obs.value, "source": obs.source,
            })

    def advance(self, *, max_reads=None):
        """Perform up to max_reads new reads. Resume by calling again on this session."""
        if max_reads is not None and (type(max_reads) is not int or max_reads < 0):
            raise ValueError("max_reads must be a non-negative integer")
        if self._report is not None:
            return deepcopy(self._report)
        start = self._reads
        while self._pending:
            if max_reads is not None and self._reads - start >= max_reads:
                return {"status": "paused", "answers": {}, "spent": self._spent,
                        "reads": self._reads, "pending": len(self._pending)}
            (axis, actor), batch = self._pending.popleft()
            self._verify(axis, actor, batch)
        self._report = self._finish()
        return deepcopy(self._report)

    def _finish(self):
        origins = dict(self._task.origins)
        evidence, roots, conflicts = {}, {}, dict(self._disputed)
        for axis, rows in sorted(self._inputs.items()):
            rows.sort(key=lambda row: row["claim_id"])
            if axis in conflicts or any(not same(row["value"], rows[0]["value"]) for row in rows):
                conflicts[axis] = conflicts.get(axis, []) + rows
                continue
            if axis in self._unfinished:
                continue
            roots[axis] = sorted(source_roots((row["source"] for row in rows), self._task.origins))
            # A single axis may have multiple attestations. For confirmation,
            # a second path must be independent of all originals on this one.
            source = "axis-" + fingerprint((axis, roots[axis]))
            while source in origins or source in roots[axis]:
                source += "-"
            origins[source] = tuple(roots[axis])
            evidence[axis] = Observation("known", rows[0]["value"], source)

        # Reuse already paid observations. No model, reader, old answers or
        # executable rules from the bundles are available to this execution.
        task = replace(self._task, origins=origins)
        policy = replace(self._limits, read_budget=0, review="all")
        execution = _Execution(self._domain, task, None, None, None, None, policy,
                               evidence=evidence)
        result = execution.run()
        affected = {route.goal for route in self._plan.routes
                    if not (self._unfinished | conflicts.keys()).isdisjoint(route.observations)}
        answers = {k: v for k, v in result.answers.items() if k not in affected}
        paths, support, confirmed = {}, {}, []
        for audit in result.audit:
            if audit.goal not in answers:
                continue
            routes = []
            for path in audit.paths:
                if path.status != "supported":
                    continue
                operands = path.route.observations
                rows = [r for k in operands for r in self._inputs[k]]
                routes.append({
                    "axes": list(operands), "rule_refs": list(path.route.rules),
                    "actors": sorted({r["actor_id"] for r in rows}),
                    "claim_refs": sorted({r["claim_id"] for r in rows}),
                    "evidence_refs": sorted({r["evidence_id"] for r in rows}),
                    "sources": sorted({source_id(self._scope, root)
                                       for k in operands for root in roots[k]}),
                })
            paths[audit.goal] = routes
            support[audit.goal] = len({src for path in routes for src in path["sources"]})
            if audit.disjoint:
                confirmed.append(audit.goal)
        status = result.status
        if self._unfinished:
            status = "read_limit"
        if conflicts or result.conflict:
            status = "conflict"
        inputs = {axis: {"evidence_refs": [row["evidence_id"] for row in self._inputs[axis]],
                         "sources": sorted(source_id(self._scope, root) for root in originals)}
                  for axis, originals in roots.items()}
        return {
            "status": status, "scope": self._scope, "answers": answers, "paths": paths,
            "inputs": inputs, "needs": list(result.needs),
            "support": support, "confirmed": sorted(confirmed), "conflicts": conflicts,
            "rule_conflicts": _rule_conflicts(result, self._inputs),
            "missing": sorted(set(task.goals).difference(answers)),
            "rejected": [{"id": k, "reason": v} for k, v in sorted(self._rejected)],
            "spent": self._spent, "reads": self._reads, "checks": execution.checks,
        }
