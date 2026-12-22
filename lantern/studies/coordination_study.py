"""Controlled ablation of role count, source diversity and input coverage.

Run with python -m lantern.coordination_study. All inputs are synthetic.
No model, external service, or production state is used.
"""

from itertools import product
import json
from time import perf_counter

from lantern.core import Axis
from lantern.framework import (AgentTask, ExperimentMatrix, ExperimentSplit, Lantern, Limits,
                        Observation, OperationActivationManager, OperationBinding, OperationCandidate,
                        OperationCatalog,
                        PartitionIdentity, ProjectionPlugin, ProjectionRequest,
                        ReprojectionSession, Rule, StrategyResult, Task)
from lantern.framework.contracts import fingerprint
from lantern.framework.agents.projection_proof import domain_digest
from lantern.theory import Field, Principle


# A tuple is one role. Each entry binds an allowed axis to a source.
LEFT = ("inflow", "ledger-in")
RIGHT = ("outflow", "ledger-out")
STRATEGIES = {
    "single_partial": ((LEFT,),),
    "repeat": ((LEFT,), (LEFT,)),
    "corroborate": ((LEFT,), (("inflow", "ledger-in-2"),)),
    "split_shared": ((LEFT,), (("outflow", "ledger-in"),)),
    "split_distinct": ((LEFT,), (RIGHT,)),
    "single_full": ((LEFT, RIGHT),),
}


def _rows(label, pairs):
    return {f"{label}-{i}": {"inflow": a, "outflow": b} for i, (a, b) in enumerate(pairs)}


def _partition(label, rows):
    return PartitionIdentity("synthetic-" + label, "1", fingerprint(rows))


def _difference(candidate):
    return Rule(candidate.key, candidate.input_keys, candidate.output[0], "Net change?",
                candidate.principle, lambda v: v["inflow"] - v["outflow"],
                lambda v, net: net + v["outflow"] == v["inflow"],
                operator="difference", field=Field("unit", "net", "ledger"))


def _activate(fit, validation, split):
    principle = Principle("balance", "arithmetic", "Net is inflow less outflow",
                          "Same unit and interval", "Adding outflow restores inflow",
                          "The recovered inflow differs", "Integer subtraction identity")
    proposal = OperationCandidate(
        "balance", "difference", (("inflow", "unit"), ("outflow", "unit")),
        ("net", "unit"), "ledger", "ledger", principle, "Check net change on paired readings",
        "synthetic", (split.training, split.validation), input_keys=("inflow", "outflow"))
    base = Lantern((Axis("inflow", "Units in?"), Axis("outflow", "Units out?")), version="base")
    trials = {partition: {key: (row, row["inflow"] - row["outflow"]) for key, row in rows.items()}
              for partition, rows in ((split.training, fit), (split.validation, validation))}
    inputs = (("inflow", Field("unit", "inflow", "ledger")),
              ("outflow", Field("unit", "outflow", "ledger")))
    binding = OperationBinding(principle, "difference", inputs, Field("unit", "net", "ledger"),
                               _difference)
    manager = OperationActivationManager(base, catalog=OperationCatalog("ledger-v1", (binding,)),
                                         protected=("inflow", "outflow"))
    graded = manager.trial(proposal, _difference, trials)
    return manager.activate(graded, _difference, version="control-v1")


def _reader(assignments, row):
    # The role holds only its own slice of the material.
    allowed = {axis: Observation("known", row[axis], source) for axis, source in assignments}

    def read(task, axis):
        return allowed[axis.key]

    return read


def _run_case(domain, subject, row, roles, *, budget, pause):
    task = Task(subject, ("net",))
    agent = AgentTask("control-" + subject, "net change", budget=budget)
    readers, bundles = {}, []
    initial = 0
    for i, assignments in enumerate(roles):
        actor = f"role-{i}"
        readers[actor] = _reader(assignments, row)
        keys = tuple(axis for axis, _ in assignments)
        request = ProjectionRequest(
            subject, keys, task_id=agent.task_id, actor_id=actor, version=domain.version,
            axes=tuple(domain.axes[k] for k in keys), invocation_id="observation",
            limits=Limits(read_budget=budget - initial))
        response = ProjectionPlugin().project(request, reader=readers[actor])
        initial += response.result.spent
        bundles.append(response.to_dict()["bundle"])
    session = ReprojectionSession(agent, task, domain, bundles, readers=readers,
                                  limits=Limits(read_budget=budget - initial, checks=1))
    result = session.advance(max_reads=1 if pause else None)
    paused = result["status"] == "paused"
    if paused:
        result = session.advance()
    return result, initial, paused


def run_study(*, pause=True, timing=False):
    """Freeze the allocation before any scored input is sent to a role."""
    fit = _rows("fit", ((8, 4), (1, 7)))
    validation = _rows("validation", ((6, 6), (3, 8)))
    calibration = _rows("calibration", ((4, 5),))
    test = _rows("test", product(range(3), repeat=2))
    split = ExperimentSplit(*(_partition(k, rows) for k, rows in (
        ("fit", fit), ("calibration", calibration), ("validation", validation), ("test", test))))
    domain = _activate(fit, validation, split)
    key, row = next(iter(calibration.items()))
    calibration_run, initial, _ = _run_case(domain, key, row, STRATEGIES["single_full"],
                                             budget=4, pause=False)
    if calibration_run["status"] != "resolved":
        raise RuntimeError("control budget calibration did not settle the full observation")
    read_limit = initial + calibration_run["spent"]
    matrix = ExperimentMatrix(split, strategies=tuple(STRATEGIES), samples=tuple(test),
                              budget=len(test) * (read_limit + 1))
    protocol = fingerprint((matrix.protocol_digest, STRATEGIES, read_limit, 1, domain_digest(domain)))
    metrics = {}
    for strategy, roles in STRATEGIES.items():
        start = perf_counter()
        predictions = {}
        costs = dict(projection=0, recheck=0, checks=0, missing=0, conflicts=0,
                     paused=0, source_total=0, independent_confirmations=0)
        complete = True
        for subject, row in test.items():
            result, initial, paused = _run_case(domain, subject, row, roles,
                                                 budget=read_limit, pause=pause)
            predictions[subject] = result["answers"].get("net")
            costs["projection"] += initial
            costs["recheck"] += result["spent"]
            costs["checks"] += result["checks"]
            costs["paused"] += int(paused)
            costs["missing"] += int("net" not in result["answers"])
            costs["conflicts"] += int(result["status"] == "conflict")
            costs["source_total"] += len({src for item in result["inputs"].values()
                                         for src in item["sources"]})
            costs["independent_confirmations"] += len(result["confirmed"])
            complete &= result["status"] in ("resolved", "needs_evidence", "conflict")
        if timing:
            costs["elapsed_ms"] = round(1000 * (perf_counter() - start), 3)
        metrics[strategy] = costs
        matrix.record(StrategyResult(strategy, 1 - costs["missing"] / len(test),
                                     read_cost=costs["projection"] + costs["recheck"],
                                     check_cost=costs["checks"], search_complete=complete,
                                     effective_axes=len({a for role in roles for a, _ in role})),
                      predictions=predictions)
    labels = {key: row["inflow"] - row["outflow"] for key, row in test.items()}
    report = matrix.finalize_labels(labels)
    return {"synthetic": True, "protocol": protocol, "read_limit": read_limit,
            "check_limit": 1, "metrics": metrics, "report": report}


if __name__ == "__main__":
    print(json.dumps(run_study(timing=True), ensure_ascii=False, indent=2))
