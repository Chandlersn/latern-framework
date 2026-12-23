"""Projection identity, supported routes and structural checks for public bundles.

A digest detects inconsistent records. It cannot confer trust on an imported
bundle. Only a fresh local run can establish an answer from trusted inputs.
"""

from collections.abc import Mapping
from uuid import uuid4

from ..contracts import fingerprint, name, same


def identity(agent, task, version, *, invocation_id, actor_id, material_version):
    return {
        "task_id": agent.task_id, "workspace": agent.workspace,
        "subject": task.subject, "revision": task.revision, "domain_version": version,
        "material_version": task.revision if material_version is None else name(material_version),
        "actor_id": name(actor_id),
        "invocation_id": uuid4().hex if invocation_id is None else name(invocation_id),
    }


def projection_id(scope):
    return "projection-" + fingerprint(scope)


def source_id(scope, source):
    if source is None:
        return None
    return fingerprint((scope["workspace"], scope["subject"], scope["revision"],
                        scope["material_version"], source))


def domain_digest(domain):
    # Exclude executable callbacks. Bind their registered semantics and domain version.
    rules = [(r.key, r.inputs, r.output, r.question, r.principle, r.expression,
              r.operator, r.field) for r in domain.rules.values()]
    identity = (domain.version, domain.axes, rules)
    if domain.preferred_axes:
        identity += (domain.preferred_axes,)
    if domain.reorder is not None:
        identity += ("adaptive-order",)
    if domain.stop_guard is not None:
        identity += (domain.stop_guard.digest,)
    return fingerprint(identity)


def input_digest(task, domain, facts, documents_digest, memory, limits):
    return fingerprint((task, task.origins, domain_digest(domain), facts or {},
                        documents_digest, memory, limits))


def supported_paths(result, evidence):
    by_axis = {record.axis: record.evidence_id for record in evidence
               if record.status == "known" and record.lifecycle == "valid"}
    return {
        audit.goal: tuple({
            "evidence_refs": tuple(by_axis[k] for k in path.route.observations),
            "rule_refs": path.route.rules,
            "seeds": path.route.seeds,
        } for path in audit.paths if path.status == "supported")
        for audit in result.audit if audit.goal in result.answers
    }


def dependencies(paths):
    return tuple(tuple(sorted({ref for path in paths for ref in path[key]}))
                 for key in ("evidence_refs", "rule_refs"))


def seal(payload, scope, digest, paths, evidence, claims):
    body = {"identity": scope, "input_digest": digest, "paths": paths}
    body["digest"] = fingerprint((payload, body, evidence, claims))
    return body


def validate_import(task, events, evidence, claims):
    """Verify event membership and internal consistency, including legacy refs."""
    records = {record.evidence_id: record for record in evidence}
    derived = {claim.claim_id: claim for claim in claims}
    seen, used, claimed = set(), set(), set()
    for event in events:
        p = event.payload
        if event.kind != "projection_completed" or "projection_id" not in p:
            continue
        pid = p["projection_id"]
        if pid in seen or p["task_id"] != task.task_id:
            raise ValueError("projection identity is not unique within the task")
        seen.add(pid)
        obs = tuple(records[k] for k in p.get("evidence_refs", ()))
        answers = tuple(derived[k] for k in p.get("claim_refs", ()))
        used.update(p.get("evidence_refs", ()))
        claimed.update(p.get("claim_refs", ()))
        for item in (*obs, *answers):
            if (item.projection_id != pid or item.subject != p["subject"]
                    or item.revision != p["revision"]
                    or item.source_scope != f"{item.subject}@{item.revision}"):
                raise ValueError("projection record belongs to another scope")
        if "claim_refs" in p and (len(answers) != len(p["answers"])
                                  or {c.key for c in answers} != set(p["answers"])):
            raise ValueError("projection answers do not match claims")
        expected = "stale" if p["stale"] else (
            "verified" if p["status"] == "resolved" else "candidate")
        for claim in answers:
            if (claim.status != expected or not same(claim.value, p["answers"][claim.key])
                    or not set(claim.evidence_refs).issubset(p.get("evidence_refs", ()))):
                raise ValueError("claim does not match projection event")
        if "provenance" not in p:
            continue  # Older bundles are retained only as reported data.
        proof = p["provenance"]
        if not isinstance(proof, Mapping):
            raise ValueError("invalid projection provenance")
        scope = proof.get("identity")
        if not isinstance(scope, Mapping) or projection_id(scope) != pid:
            raise ValueError("projection identity mismatch")
        if scope.get("workspace") != task.workspace or any(
                scope.get(key) != p[key] for key in ("task_id", "subject", "revision", "domain_version")):
            raise ValueError("projection scope mismatch")
        for key in ("material_version", "actor_id", "invocation_id"):
            name(scope.get(key))
        if "claim_refs" not in p and "evidence_refs" not in p and not obs and not answers:
            continue  # Historical event-only exports contain no indexable records.
        paths = proof.get("paths")
        if not isinstance(paths, Mapping) or set(paths) != set(p["answers"]):
            raise ValueError("missing projection paths")
        for record in obs:
            if record.source_id != source_id(scope, record.source):
                raise ValueError("evidence source mismatch")
        accepted = {r["rule"] for cycle in p["cycles"] for r in cycle["reviews"]
                    if r["status"] == "accepted"}
        for claim in answers:
            routes = paths[claim.key]
            if not isinstance(routes, tuple):
                raise ValueError("invalid supported routes")
            for route in routes:
                if (not isinstance(route, Mapping)
                        or set(route) != {"seeds", "rule_refs", "evidence_refs"}
                        or any(not isinstance(refs, tuple) or
                               any(not isinstance(k, str) for k in refs) for refs in route.values())):
                    raise ValueError("invalid route references")
            if dependencies(routes) != (claim.evidence_refs, claim.rule_refs):
                raise ValueError("claim dependencies mismatch")
            if not set(claim.rule_refs).issubset(accepted):
                raise ValueError("claim uses an unaccepted rule")
            for ref in claim.evidence_refs:
                record = records[ref]
                if record.status != "known" or record.lifecycle != "valid":
                    raise ValueError("claim uses unavailable evidence")
                if record.axis == claim.key and not same(record.value, claim.value):
                    raise ValueError("direct answer differs from observation")
        original = {k: v for k, v in p.items() if k != "provenance"}
        if proof != seal(original, scope, name(proof.get("input_digest")), paths, obs, answers):
            raise ValueError("projection provenance digest mismatch")
    if used != records.keys() or claimed != derived.keys():
        raise ValueError("unbound projection evidence or claim")
