"""Recheck public proposals against local observations in one bounded process."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import replace

from .agent_contracts import AgentState, AgentTask
from ..contracts import Limits, Observation, Task, fingerprint, name, names, same, source_roots
from ..engine import Lantern, _Execution
from .projection_proof import domain_digest, source_id


def _proposals(bundles, scope, rejected):
    """Drop malformed, obsolete and ambiguous invocations before any reads."""
    submissions = defaultdict(dict)
    for bundle in bundles:
        try:
            state = AgentState.from_dict(bundle["agent"])
        except (AttributeError, KeyError, TypeError, ValueError, IndexError):
            rejected.add((fingerprint(bundle), "invalid_bundle"))
            continue
        evidence = {e.evidence_id: e for e in state.evidence}
        claims = {c.claim_id: c for c in state.claims}
        for event in state.events:
            p = event.payload
            if event.kind != "projection_completed" or "projection_id" not in p:
                continue
            pid = p["projection_id"]
            provenance = p.get("provenance")
            if not provenance:
                rejected.add((pid, "legacy_unverified"))
                continue
            identity = provenance["identity"]
            if any(identity.get(k) != v for k, v in scope.items()):
                rejected.add((pid, "scope_mismatch"))
                continue
            submissions[pid][fingerprint(p)] = (p, claims, evidence)

    for pid, variants in sorted(submissions.items()):
        if len(variants) != 1:
            rejected.add((pid, "conflicting_invocation"))
            continue
        p, claims, evidence = next(iter(variants.values()))
        if not p.get("claim_refs"):
            rejected.add((pid, "no_claims"))
            continue
        for ref in p["claim_refs"]:
            yield p, claims[ref], evidence


def _matched_sources(task, claim, event, records, result, withdrawn):
    """Only supported, independently recomputed routes can establish a claim."""
    if claim.key not in result.answers or not same(claim.value, result.answers[claim.key]):
        return set()
    known = {k: obs for cycle in result.cycles for k, obs in cycle.observed.items()
             if obs.status == "known"}
    supported = {(path.route.observations, path.route.rules)
                 for audit in result.audit if audit.goal == claim.key
                 for path in audit.paths if path.status == "supported" and not path.route.seeds}
    sources = set()
    proof = event["provenance"]
    for route in proof["paths"][claim.key]:
        refs = route["evidence_refs"]
        if not refs or route["seeds"] or not withdrawn.isdisjoint(refs):
            continue
        observations = [records[r] for r in refs]
        if (tuple(r.axis for r in observations), route["rule_refs"]) not in supported:
            continue
        if any(r.axis not in known or known[r.axis].source != r.source
               or not same(known[r.axis].value, r.value) for r in observations):
            continue
        roots = source_roots((r.source for r in observations), task.origins)
        origins = {source_id(proof["identity"], root) for root in roots}
        if withdrawn.isdisjoint(origins) and withdrawn.isdisjoint(r.source_id for r in observations):
            sources.update(origins)
    return sources


def _revoked_axes(batch, withdrawn, task, scope):
    """Exclude withdrawn observations before they can unlock downstream rules."""
    removed, available = set(), set()
    for claim, _, records in batch:
        for ref in claim.evidence_refs:
            record = records[ref]
            roots = task.origins.get(record.source, (record.source,))
            if (ref in withdrawn or record.source_id in withdrawn or
                    any(source_id(scope, root) in withdrawn for root in roots)):
                removed.add(record.axis)
            else:
                available.add(record.axis)
    return removed - available


def _context(agent, task, domain, readers, material_version, limits):
    if not isinstance(agent, AgentTask) or not isinstance(task, Task) or not isinstance(domain, Lantern):
        raise TypeError("coordination requires AgentTask, Task and Lantern")
    if not isinstance(readers, Mapping) or not isinstance(limits, Limits):
        raise TypeError("invalid reader registry or limits")
    if agent.revision != task.revision:
        raise ValueError("task and agent revisions differ")
    scope = dict(task_id=agent.task_id, workspace=agent.workspace, subject=task.subject,
                 revision=task.revision, domain_version=domain.version,
                 material_version=task.revision if material_version is None else name(material_version))
    budget = min((n for n in (agent.budget, limits.read_budget) if n is not None), default=None)
    return scope, budget


def coordinate_projections(agent, task, domain, bundles, *, readers, material_version=None,
                           withdrawn=(), limits=Limits(), reproject=False):
    """Recheck submitted answers, or reproject locally verified inputs on explicit request.

    A reader maps (task, axis) to an Observation. Only the host supplies
    readers, rules and budget. A bundle cannot provide executable callbacks.
    """
    if type(reproject) is not bool:
        raise TypeError("reproject must be a boolean")
    if reproject:
        from .cooperative_projection import ReprojectionSession
        return ReprojectionSession(agent, task, domain, bundles, readers=readers,
                                   material_version=material_version, withdrawn=withdrawn,
                                   limits=limits).advance()
    scope, budget = _context(agent, task, domain, readers, material_version, limits)
    blocked = set(names(withdrawn))
    rejected, pending = set(), defaultdict(list)
    digest = domain_digest(domain)
    for event, claim, records in _proposals(bundles, scope, rejected):
        actor = event["provenance"]["identity"]["actor_id"]
        if event.get("domain_digest") != digest:
            rejected.add((claim.claim_id, "domain_mismatch"))
        elif claim.key not in task.goals or claim.status != "verified":
            rejected.add((claim.claim_id, "ineligible_claim"))
        elif actor not in readers:
            rejected.add((claim.claim_id, "no_local_reader"))
        else:
            pending[actor].append((claim, event, records))

    spent = reads = checks = 0
    verified = defaultdict(list)
    for actor, batch in sorted(pending.items()):
        revoked = _revoked_axes(batch, blocked, task, scope) if blocked else set()

        def read(current, axis):
            nonlocal spent, reads
            spent += axis.cost
            reads += 1
            value = readers[actor](current, axis)
            if blocked and isinstance(value, Observation) and value.status == "known":
                roots = source_roots((value.source,), task.origins)
                if (source_id(scope, value.source) in blocked or
                        any(source_id(scope, root) in blocked for root in roots)):
                    return Observation("unknown")
            return value

        remaining = None if budget is None else budget - spent
        if remaining == 0 or checks >= limits.checks:
            rejected.update((c.claim_id, "budget_exhausted") for c, _, _ in batch)
            continue
        bounded = replace(limits, read_budget=remaining, checks=limits.checks - checks)
        try:
            unavailable = {k: Observation("unknown") for k in revoked}
            result = _Execution(domain, task, None, read, None, None, bounded,
                                evidence=unavailable).run()
        except Exception:
            # Failure of an embedding reader must not discard other agents' records.
            rejected.update((c.claim_id, "verification_failed") for c, _, _ in batch)
            continue
        checks += sum(len(cycle.reviews) for cycle in result.cycles)
        for claim, event, records in batch:
            roots = _matched_sources(task, claim, event, records, result, blocked)
            if not roots:
                reason = "budget_exhausted" if result.status in ("read_limit", "check_limit") else "unconfirmed"
                rejected.add((claim.claim_id, reason))
                continue
            verified[claim.key].append({"claim_id": claim.claim_id, "actor_id": actor,
                                        "value": claim.value, "sources": sorted(roots)})
    answers, conflicts, support = {}, {}, {}
    for goal, submissions in sorted(verified.items()):
        submissions.sort(key=lambda x: x["claim_id"])
        if any(not same(s["value"], submissions[0]["value"]) for s in submissions):
            conflicts[goal] = submissions
        else:
            answers[goal] = submissions[0]["value"]
            support[goal] = len({root for s in submissions for root in s["sources"]})
    status = "conflict" if conflicts else (
        "resolved" if set(answers) == set(task.goals) else "needs_evidence")
    return {"status": status, "answers": answers, "verified": dict(verified),
            "support": support, "conflicts": conflicts, "scope": scope,
            "rejected": [{"id": key, "reason": reason} for key, reason in sorted(rejected)],
            "spent": spent, "reads": reads, "checks": checks}
