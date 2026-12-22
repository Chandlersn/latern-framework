"""JSON-lines process adapter for the Lantern ProjectionPlugin.

The adapter keeps the process boundary small. A host sends one JSON object per
line and receives one JSON object per line. The operation registry below is the
single source for the host-visible operation names and their model policy. A
process can use deterministic facts or the optional Agnes provider selected by
the request or command-line default. A host provider can also use a nested
JSON-lines handshake to call the embedding Agent's current model.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from collections.abc import Mapping
from fractions import Fraction

# JSON-lines output must be UTF-8 on every platform. On Windows the child's
# stdout defaults to the system locale (GBK), which corrupts non-ASCII fields.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="strict")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    # Streams without reconfigure (e.g. captured StringIO in tests) are left as-is.
    pass

from .architecture import architecture_manifest
from .core import Axis
from .discovery import Projection
from .theory import Principle
from .framework.agents.axis_quality import AxisFeedback, AxisQualityPolicy, AxisQualityStore
from .framework.evaluation.conditions import (ConditionCandidate, calibrate_candidate,
                                   plan_conditions, reduce_conditions)
from .framework.operations.operation_candidates import OperationCandidate, review_candidate
from .framework import (AgentState, AgnesClient, EvidenceIndex, InquirySession,
                        JsonStateStore, Lantern, PartitionIdentity, ProjectionPlugin,
                        ProjectionRequest, Recut, RiskTable, Task)
from .framework.evaluation.relations import contrast, direction_margin
from .framework.agents.agent_contracts import AxisSpec
from .framework.contracts import fingerprint, name


MAX_LINE_BYTES = 2 * 1024 * 1024


# These are host operations, distinct from PluginManifest.capabilities. The
# latter describes the core projection plugin, while this registry describes
# the JSON-lines surface exposed by a host such as DSH.
HOST_OPERATION_SPECS = (
    {"name": "describe", "kind": "metadata", "requires_model": False},
    {"name": "project", "kind": "projection", "requires_model": True},
    {"name": "architecture", "kind": "metadata", "requires_model": False},
    {"name": "evidence", "kind": "index", "requires_model": False},
    {"name": "distill", "kind": "memory", "requires_model": False},
    {"name": "axis_quality", "kind": "quality", "requires_model": False},
    {"name": "relations", "kind": "relation", "requires_model": False},
    {"name": "conditions", "kind": "reduction", "requires_model": False},
    {"name": "review_operation", "kind": "quality", "requires_model": False},
    {"name": "research", "kind": "research", "requires_model": True},
)
HOST_OPERATION_NAMES = tuple(item["name"] for item in HOST_OPERATION_SPECS)


def host_operation_manifest():
    """Return the host operation contract as JSON-compatible data."""
    return [dict(item) for item in HOST_OPERATION_SPECS]


class HostModel:
    """Bridge structured model calls to the embedding host over JSON Lines."""

    def __init__(self, stream_in, stream_out):
        self.stream_in = stream_in
        self.stream_out = stream_out
        self._sequence = 0
        # Studies record token accounting after each call. The host bridge does
        # not own token counts, but must expose the attribute so the same study
        # code can run with AgnesClient or the host model.
        self.last_total_tokens = None

    def __call__(self, request):
        self._sequence += 1
        request_id = f"model-{self._sequence}"
        self.stream_out.write(json.dumps(
            {"type": "model_request", "id": request_id, "request": request},
            ensure_ascii=False, separators=(",", ":"),
        ) + "\n")
        self.stream_out.flush()
        while True:
            try:
                raw = next(self.stream_in)
            except StopIteration as error:
                raise RuntimeError("host model stream closed before a response") from error
            if isinstance(raw, bytes):
                if len(raw) > MAX_LINE_BYTES:
                    raise ValueError("model response exceeds the size limit")
                raw = raw.decode("utf-8")
            if len(raw.encode("utf-8")) > MAX_LINE_BYTES:
                raise ValueError("model response exceeds the size limit")
            try:
                response = json.loads(raw)
            except (json.JSONDecodeError, UnicodeDecodeError) as error:
                raise ValueError("model response must be valid JSON") from error
            if not isinstance(response, Mapping):
                raise ValueError("model response must be an object")
            if response.get("type") != "model_response" or response.get("id") != request_id:
                raise ValueError("model response id does not match the pending request")
            if response.get("ok") is not True:
                raise RuntimeError(str(response.get("error", "host model failed")))
            value = response.get("response")
            if not isinstance(value, Mapping):
                raise ValueError("host model response must be an object")
            return value


def _error(code, message, request_id=None):
    response = {"ok": False, "error": {"code": code, "message": message}}
    if request_id is not None:
        response["id"] = request_id
    return response


def _architecture(payload):
    """Return the canonical layer map as data; no runtime context required."""
    manifest = architecture_manifest()
    layers = manifest["layers"]
    only = payload.get("layers")
    if only is not None:
        if not isinstance(only, (tuple, list)) or any(not isinstance(v, str) for v in only):
            raise ValueError("layers must be a list of layer keys")
        wanted = set(only)
        layers = [layer for layer in layers if layer["key"] in wanted]
    return {"manifest": {**manifest, "layers": layers}}


def _evidence(payload):
    """Index prior projection bundles and answer provenance queries."""
    bundles = payload.get("bundles")
    if not isinstance(bundles, (tuple, list)):
        raise ValueError("bundles must be a list of projection bundles")
    index = EvidenceIndex()
    for bundle in bundles:
        agent = bundle.get("agent") if isinstance(bundle, Mapping) else None
        if not isinstance(agent, Mapping):
            raise ValueError("each bundle must contain an agent mapping")
        index = index.merge_state(_bundle_state(agent))
    filters = payload.get("filters", {})
    if not isinstance(filters, Mapping):
        raise ValueError("filters must be a mapping")
    evidence_filters = filters.get("evidence", {})
    claim_filters = filters.get("claims", {})
    if not isinstance(evidence_filters, Mapping) or not isinstance(claim_filters, Mapping):
        raise ValueError("evidence and claim filters must be mappings")
    return {"index": {"fingerprint": index.fingerprint,
                      "evidence_count": len(index.evidence),
                      "source_count": index.source_count,
                      "claim_count": len(index.claims)},
            "evidence": [item.to_dict() for item in index.find_evidence(**evidence_filters)],
            "claims": [item.to_dict() for item in index.find_claims(**claim_filters)]}


def _bundle_state(agent):
    """Restore the public AgentState an EvidenceIndex can consume."""
    return AgentState.from_dict(dict(agent))


def _distill(payload, *, state_dir=None):
    """Rebuild a session, optionally persist it, then replay/withhold once."""
    store_key = payload.get("store_key")
    if store_key is not None and (not isinstance(store_key, str) or not store_key):
        raise ValueError("store_key must be a non-empty string")
    restore = payload.get("restore", False)
    if type(restore) is not bool:
        raise ValueError("restore must be a boolean")
    if restore and store_key is None:
        raise ValueError("restore requires store_key")
    if store_key is not None and state_dir is None:
        raise ValueError("store_key requires a configured state directory")
    store = JsonStateStore(state_dir) if store_key is not None else None
    if restore:
        saved = store.load(store_key)
        if not isinstance(saved, Mapping):
            raise ValueError("distill state has an unexpected envelope")
        if saved.get("format") == "lantern.distill.v1":
            raise ValueError("legacy distill state has no result digest, rerun from trusted facts")
        if set(saved) != {"format", "request", "result", "result_digest"}:
            raise ValueError("distill state has an unexpected envelope")
        if saved["format"] != "lantern.distill.v2":
            raise ValueError("distill state format is unsupported")
        seed = saved["request"]
        if not isinstance(seed, Mapping) or set(seed) != {"subject", "goals", "axes", "facts", "version"}:
            raise ValueError("unexpected distill state request")
        replay_payload = dict(seed)
        replay_payload["replay"] = payload.get("replay", True)
        replay_payload["withhold"] = payload.get("withhold", ())
        report = _distill(replay_payload)
        if (report["to_dict"] != saved["result"]
                or report["result_digest"] != saved["result_digest"]):
            raise ValueError("distill state digest mismatch")
        report["store_key"] = store_key
        report["restored"] = True
        return report

    subject = payload.get("subject", "distill")
    goals = payload.get("goals", ())
    axes_payload = payload.get("axes", ())
    facts = payload.get("facts", {})
    if not isinstance(goals, (tuple, list)) or not all(isinstance(g, str) for g in goals) or not goals:
        raise ValueError("distill requires a non-empty goals list")
    if not isinstance(axes_payload, (tuple, list)) or not all(isinstance(a, Mapping) for a in axes_payload):
        raise ValueError("distill axes must be a list of mappings")
    if not isinstance(facts, Mapping):
        raise ValueError("distill facts must be a mapping")
    axes = tuple(Axis(a["key"], a["question"], a.get("cost", 1),
                      tuple(a.get("fields", ()))) for a in axes_payload)
    version = payload.get("version", "distill-v1")
    app = Lantern(axes, version=version)
    session = InquirySession(app, facts=dict(facts))
    task = Task(subject, tuple(goals))
    asked = session.ask(task)
    memory = session.distill()
    report = {"status": memory.status, "axes": list(memory.axes),
              "omitted": list(memory.omitted), "cost": memory.cost,
              "optimal": memory.optimal, "to_dict": memory.to_dict(),
              "asked_status": asked.result.status if asked.result else None}
    replay = payload.get("replay", True)
    if replay:
        replayed = memory.replay(task) if memory.status == "ready" else None
        report["replay"] = ({"status": replayed.status,
                             "answers": dict(replayed.answers)} if replayed else None)
    withhold = payload.get("withhold", ())
    if isinstance(withhold, str):
        withhold = (withhold,)
    if not isinstance(withhold, (tuple, list)):
        raise ValueError("withhold must be an axis key or a list of axis keys")
    report["without"] = {key: memory.without(key).to_dict()
                         for key in withhold if key in memory.axes}
    seed = {"subject": subject, "goals": list(goals),
            "axes": [dict(axis) for axis in axes_payload],
            "facts": dict(facts), "version": version}
    report["result_digest"] = fingerprint((seed, report["to_dict"], asked.result))
    if store is not None:
        store.save(store_key, {"format": "lantern.distill.v2",
                               "request": seed, "result": report["to_dict"],
                               "result_digest": report["result_digest"]})
        report["store_key"] = store_key
        report["restored"] = False
    return report


def _axis_quality(payload):
    """Apply typed axis registrations and feedback to an immutable quality store."""
    raw_store = payload.get("store")
    if raw_store is None:
        policy_payload = payload.get("policy", {})
        if not isinstance(policy_payload, Mapping):
            raise ValueError("axis quality policy must be a mapping")
        store = AxisQualityStore(policy=AxisQualityPolicy(**dict(policy_payload)))
    else:
        store = AxisQualityStore.from_dict(raw_store)
    specs = []
    raw_specs = payload.get("specs", ())
    if not isinstance(raw_specs, (tuple, list)):
        raise ValueError("axis quality specs must be a list")
    for item in raw_specs:
        specs.append(AxisSpec.from_dict(item))
        store = store.register(specs[-1])
    raw_feedback = payload.get("feedback", ())
    if not isinstance(raw_feedback, (tuple, list)):
        raise ValueError("axis quality feedback must be a list")
    for item in raw_feedback:
        if not isinstance(item, Mapping):
            raise ValueError("axis quality feedback entries must be mappings")
        store = store.record(AxisFeedback(**dict(item)))
    raw_statuses = payload.get("statuses", ())
    if isinstance(raw_statuses, Mapping):
        raw_statuses = tuple({"axis_key": key, "status": value}
                             for key, value in raw_statuses.items())
    if not isinstance(raw_statuses, (tuple, list)):
        raise ValueError("axis quality statuses must be a list or mapping")
    for item in raw_statuses:
        if not isinstance(item, Mapping) or set(item) != {"axis_key", "status"}:
            raise ValueError("axis quality status entries must contain axis_key and status")
        store = store.set_status(item["axis_key"], item["status"])
    filter_payload = payload.get("filter")
    filtered = ()
    if filter_payload is not None:
        if not isinstance(filter_payload, Mapping):
            raise ValueError("axis quality filter must be a mapping")
        filter_specs = tuple(AxisSpec.from_dict(item)
                             for item in filter_payload.get("specs", ()))
        filtered = store.filter_specs(
            filter_specs,
            include_unrated=filter_payload.get("include_unrated", True),
            minimum_score=filter_payload.get("minimum_score", 0.0),
        )
    return {
        "store": store.to_dict(),
        "qualities": [item.to_dict() for item in store.qualities],
        "eligible": [item.axis_key for item in store.qualities if item.eligible],
        "filtered_specs": [item.to_dict() for item in filtered],
        "fingerprint": store.fingerprint,
    }


def _relations(payload):
    """Calculate exact contrast and worst-case direction margin for a binary table."""
    counts = payload.get("counts")
    errors = payload.get("errors")
    if not isinstance(counts, (tuple, list)) or not isinstance(errors, (tuple, list)):
        raise ValueError("relations counts and errors must be lists")
    if len(counts) != len(errors) or not counts:
        raise ValueError("relations counts and errors must have the same non-zero length")
    normalized_counts, normalized_errors = [], []
    for count, error in zip(counts, errors):
        if type(count) is not int or count < 1:
            raise ValueError("relation counts must be positive integers")
        if type(error) is not int or error < 0 or error > count:
            raise ValueError("relation errors must be integers between zero and count")
        normalized_counts.append(count)
        normalized_errors.append(error)
    rates = tuple(Fraction(error, count)
                  for count, error in zip(normalized_counts, normalized_errors))
    delta = contrast(rates)
    margin = direction_margin(tuple(normalized_counts), tuple(normalized_errors))
    return {
        "contrast": float(delta),
        "contrast_fraction": str(delta),
        "direction_margin": float(margin) if margin is not None else None,
        "direction_margin_fraction": str(margin) if margin is not None else None,
        "cells": len(normalized_counts),
    }


def _condition_table(payload, prefix, cuts):
    counts = payload.get(f"{prefix}_counts")
    errors = payload.get(f"{prefix}_errors")
    if not isinstance(counts, (tuple, list)) or not isinstance(errors, (tuple, list)):
        raise ValueError(f"{prefix}_counts and {prefix}_errors must be lists")
    if len(counts) != len(errors) or len(counts) != 1 << len(cuts):
        raise ValueError(f"{prefix} table must contain exactly 2**condition_count cells")
    normalized_counts, normalized_errors = [], []
    for count, error in zip(counts, errors):
        if type(count) is not int or count < 1:
            raise ValueError(f"{prefix} counts must be positive integers")
        if type(error) is not int or error < 0 or error > count:
            raise ValueError(f"{prefix} errors must be integers between zero and count")
        normalized_counts.append(count)
        normalized_errors.append(error)
    return tuple(normalized_counts), tuple(normalized_errors)


def _partition(payload, key):
    """Parse an optional partition identity from a JSON payload."""
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ValueError(f"{key} must be a mapping with source, version and fingerprint")
    return PartitionIdentity(value.get("source"), value.get("version"),
                              value.get("fingerprint"))


def _conditions(payload):
    """Run condition reduction or budget planning from JSON aggregate tables."""
    mode = payload.get("mode", "reduce")
    if mode == "plan":
        raw_candidates = payload.get("candidates", ())
        if not isinstance(raw_candidates, (tuple, list)):
            raise ValueError("condition candidates must be a list")
        candidates = []
        for item in raw_candidates:
            if not isinstance(item, Mapping):
                raise ValueError("condition candidates must contain mappings")
            values = dict(item)
            values["retained"] = tuple(values.get("retained", ()))
            candidates.append(ConditionCandidate(**values))
        budget = payload.get("budget")
        return {"mode": "plan", "plan": plan_conditions(
            tuple(candidates), budget, search_limit=payload.get("search_limit", 10000),
        ).to_dict()}
    if mode != "reduce":
        raise ValueError("conditions mode must be reduce or plan")
    fit_counts = payload.get("fit_counts")
    if not isinstance(fit_counts, (tuple, list)) or not fit_counts:
        raise ValueError("conditions requires fit_counts")
    cell_count = len(fit_counts)
    if cell_count & (cell_count - 1):
        raise ValueError("condition tables must have a power-of-two cell count")
    condition_count = cell_count.bit_length() - 1
    cut_keys = payload.get("cut_keys", [f"condition-{i+1}" for i in range(condition_count)])
    if not isinstance(cut_keys, (tuple, list)) or len(cut_keys) != condition_count:
        raise ValueError("cut_keys must match condition_count")
    cuts = tuple(Recut(i + 1, Projection("cut", key, threshold=0), 0)
                 for i, key in enumerate(cut_keys))
    fit_counts, fit_errors = _condition_table(payload, "fit", cuts)
    has_validation = "validation_counts" in payload or "validation_errors" in payload
    if has_validation:
        validation_counts, validation_errors = _condition_table(payload, "validation", cuts)
    elif (payload.get("objective") == "validated" or payload.get("validation_partition") is not None
          or payload.get("validation_sample_ids") is not None):
        raise ValueError("validation_counts and validation_errors are required for validation")
    else:
        # Sign/exact reductions may run on fit alone. Do not attach a second identity.
        validation_counts, validation_errors = fit_counts, fit_errors
    table = RiskTable(cuts, fit_counts, fit_errors, validation_counts,
                      validation_errors, (), 0.0,
                      _partition(payload, "fit_partition"),
                      _partition(payload, "validation_partition"),
                      _partition(payload, "test_partition"),
                      payload.get("fit_sample_ids"), payload.get("validation_sample_ids"))
    reduction = reduce_conditions(
        table,
        projected=tuple(payload.get("projected", ())),
        objective=payload.get("objective", "sign"),
        min_support=payload.get("min_support", 4),
        search_limit=payload.get("search_limit", 10000),
        allow_internal_validation=payload.get("allow_internal_validation", False),
    )
    if not has_validation:
        reduction = replace(reduction, validation_basis="fit_only")
    response = {"mode": "reduce", "reduction": reduction.to_dict()}
    calibrate_key = payload.get("calibrate_key")
    if calibrate_key is not None:
        if not isinstance(calibrate_key, str) or not calibrate_key.strip():
            raise ValueError("calibrate_key must be a non-empty string")
        candidate = calibrate_candidate(
            calibrate_key, reduction,
            cost=payload.get("calibrate_cost"),
            source_scope=payload.get("calibrate_source_scope"),
        )
        response["candidate"] = candidate.to_dict()
    observed = payload.get("observed")
    if observed is not None:
        if not isinstance(observed, Mapping):
            raise ValueError("observed must be a mapping from condition number to bit")
        normalized = {int(key): value for key, value in observed.items()}
        response["next_condition"] = reduction.next_condition(normalized)
        response["label"] = reduction.label_for(normalized)
    return response


def _review_operation(payload):
    """Statically review an inert operation candidate without compiling it."""
    candidate_payload = payload.get("candidate")
    if not isinstance(candidate_payload, Mapping):
        raise ValueError("review_operation requires a candidate mapping")
    candidate = OperationCandidate.from_dict(candidate_payload)
    raw_operators = payload.get("operators", ())
    if not isinstance(raw_operators, (tuple, list)):
        raise ValueError("operators must be a list")
    operators = []
    for item in raw_operators:
        if not isinstance(item, Mapping):
            raise ValueError("operators must contain mappings")
        operators.append(type("_OperatorRef", (), {
            "key": item.get("key"),
            "input_scope": item.get("input_scope"),
            "output_scope": item.get("output_scope"),
            "principle": Principle(**item["principle"]) if "principle" in item else None,
            "inputs": tuple(tuple(slot) for slot in item.get("inputs", ())),
            "output": tuple(item.get("output", ())),
        })())
    review = review_candidate(candidate, operators)
    return {"review": review.to_dict(), "candidate_fingerprint": candidate.fingerprint}


# Studies allowed to run through the host model bridge. Each entry points to a
# module with a paired_trial(client=...) function that accepts an injected model.
RESEARCH_STUDIES = {
    "feedback": "lantern.studies.feedback_study",
    "recursion": "lantern.studies.recursion_study",
    "budget": "lantern.studies.budget_study",
    "interaction": "lantern.studies.interaction_study",
    "review": "lantern.studies.review_study",
}


def _research(payload, host_model=None):
    """Run a paired study with the host model injected instead of a standalone client."""
    if host_model is None:
        raise ValueError("research requires the host model bridge")
    study = name(payload.get("study"))
    if study not in RESEARCH_STUDIES:
        raise ValueError("study must be one of " + ", ".join(sorted(RESEARCH_STUDIES)))
    from importlib import import_module
    module = import_module(RESEARCH_STUDIES[study])
    trial = getattr(module, "paired_trial", None)
    if not callable(trial):
        raise ValueError(f"study {study} has no paired_trial entrypoint")
    result = trial(client=host_model)
    if not isinstance(result, Mapping):
        raise ValueError("study result must be a mapping")
    return dict(result)


LOCAL_OPERATION_HANDLERS = {
    "architecture": _architecture,
    "evidence": _evidence,
    "distill": _distill,
    "axis_quality": _axis_quality,
    "relations": _relations,
    "conditions": _conditions,
    "review_operation": _review_operation,
    "research": _research,
}


def _provider(payload, *, default_provider, default_model, default_timeout,
              default_max_tokens, host_model=None):
    provider = payload.get("provider", default_provider)
    if provider in (None, "none", "facts"):
        return None
    if provider == "host":
        if host_model is None:
            raise ValueError("host provider requires an embedding model bridge")
        return host_model
    if provider != "agnes":
        raise ValueError("provider must be none, host or agnes")
    return AgnesClient(
        model=payload.get("model", default_model),
        timeout=payload.get("timeout", default_timeout),
        max_tokens=payload.get("max_tokens", default_max_tokens),
    )


def handle(payload, *, plugin=None, default_provider="none", default_model=None,
           default_timeout=60, default_max_tokens=1024, host_model=None,
           state_dir=None):
    """Handle one decoded JSON request and return one JSON-compatible reply."""
    if not isinstance(payload, Mapping):
        return _error("invalid_request", "request must be a JSON object")
    request_id = payload.get("id")
    operation = payload.get("operation")
    plugin = plugin or ProjectionPlugin()
    if operation == "describe":
        return {"ok": True, "id": request_id, "operation": "describe",
                "manifest": plugin.describe(),
                "host_operations": host_operation_manifest()}
    if not isinstance(operation, str):
        return _error("invalid_operation", "operation must be a string", request_id)
    if operation in LOCAL_OPERATION_HANDLERS:
        try:
            request_payload = payload.get("request", {})
            if not isinstance(request_payload, Mapping):
                raise ValueError("request must be a mapping")
            if operation == "distill":
                response = _distill(request_payload, state_dir=state_dir)
            elif operation == "research":
                response = _research(request_payload, host_model=host_model)
            else:
                response = LOCAL_OPERATION_HANDLERS[operation](request_payload)
            return {"ok": True, "id": request_id, "operation": operation,
                    "response": response}
        except (KeyError, OSError, PermissionError, RuntimeError, TypeError, ValueError) as error:
            return _error(f"{operation}_failed", str(error), request_id)
        except Exception:
            return _error(f"{operation}_failed", "projection provider failed", request_id)
    if operation != "project":
        return _error("invalid_operation",
                      "operation must be one of " + ", ".join(HOST_OPERATION_NAMES),
                      request_id)
    request_payload = payload.get("request")
    try:
        request = ProjectionRequest.from_payload(request_payload)
        model = _provider(
            payload,
            default_provider=default_provider,
            default_model=default_model,
            default_timeout=default_timeout,
            default_max_tokens=default_max_tokens,
            host_model=host_model,
        )
        response = plugin.project(request, model=model)
        return {"ok": True, "id": request_id, "operation": "project",
                "response": response.to_dict()}
    except (KeyError, OSError, PermissionError, RuntimeError, TypeError, ValueError) as error:
        return _error("projection_failed", str(error), request_id)
    except Exception:
        # Provider implementations must not be able to turn a process error
        # into an accidental traceback or credential disclosure on stdout.
        return _error("projection_failed", "projection provider failed", request_id)


def serve(stream_in=None, stream_out=None, *, plugin=None, default_provider="none",
          default_model=None, default_timeout=60, default_max_tokens=1024,
          state_dir=None):
    """Serve JSON-lines requests until EOF and return the number of replies."""
    # Decode one UTF-8 line at a time, including nested model replies. A locale
    # decoder can otherwise fail on subsequent bytes before yielding a valid line.
    stream_in = getattr(sys.stdin, "buffer", sys.stdin) if stream_in is None else stream_in
    stream_out = sys.stdout if stream_out is None else stream_out
    count = 0
    for raw in stream_in:
        if isinstance(raw, bytes):
            if len(raw) > MAX_LINE_BYTES:
                reply = _error("request_too_large", "request exceeds the size limit")
            else:
                try:
                    raw = raw.decode("utf-8")
                except UnicodeDecodeError:
                    reply = _error("invalid_encoding", "request must be UTF-8")
                else:
                    reply = _serve_line(
                        raw, stream_in, stream_out, plugin=plugin,
                        default_provider=default_provider, default_model=default_model,
                        default_timeout=default_timeout,
                        default_max_tokens=default_max_tokens, state_dir=state_dir,
                    )
        else:
            if len(raw.encode("utf-8")) > MAX_LINE_BYTES:
                reply = _error("request_too_large", "request exceeds the size limit")
            else:
                reply = _serve_line(
                    raw, stream_in, stream_out, plugin=plugin,
                    default_provider=default_provider, default_model=default_model,
                    default_timeout=default_timeout,
                    default_max_tokens=default_max_tokens, state_dir=state_dir,
                )
        stream_out.write(json.dumps(reply, ensure_ascii=False, separators=(",", ":")) + "\n")
        stream_out.flush()
        count += 1
    return count


def _serve_line(raw, stream_in, stream_out, **kwargs):
    """Decode one outer request and run a host-model handshake when needed."""
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _error("invalid_json", "request must be one valid JSON object per line")
    if isinstance(payload, Mapping) and payload.get("provider", kwargs.get("default_provider")) == "host":
        return handle(payload, host_model=HostModel(stream_in, stream_out), **kwargs)
    return handle(payload, **kwargs)


def _decode_and_handle(raw, **kwargs):
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _error("invalid_json", "request must be one valid JSON object per line")
    return handle(payload, **kwargs)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("none", "host", "agnes"), default="none",
                        help="default model provider for project requests")
    parser.add_argument("--model", help="default Agnes model identifier")
    parser.add_argument("--timeout", type=float, default=60,
                        help="default provider timeout in seconds")
    parser.add_argument("--max-tokens", type=int, default=1024,
                        help="default provider output limit")
    parser.add_argument("--state-dir",
                        help="directory for optional cross-process distill state")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    serve(default_provider=args.provider, default_model=args.model,
          default_timeout=args.timeout, default_max_tokens=args.max_tokens,
          state_dir=args.state_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
