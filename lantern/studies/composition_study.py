"""Reproduce the finite composition checks. No test labels or external services."""

from argparse import ArgumentParser
from collections import Counter
from itertools import product
import json

from lantern.framework import (Axis, Lantern, Limits, Observation, ProjectionNetwork,
                        ProjectionNode, Task)
from lantern.framework.contracts import fingerprint
from lantern.studies.projection_study import CODES, DATASETS, WIDTH, _fit, _load, _token


def equality_network(pairs, *, grouped=False, work_limit=10000):
    """Compare two words, registering only pair tests and binary conjunctions."""
    if type(pairs) is not int or pairs < 1:
        raise ValueError("pairs must be a positive integer")
    keys = [(f"a{i}", f"b{i}") for i in range(pairs)]
    order = [k for pair in keys for k in pair]
    if grouped:
        order = order[::2] + order[1::2]
    axes = tuple(Axis(k, k) for k in order)
    same = {(a, b): str(int(a == b)) for a, b in product((0, 1), repeat=2)}
    both = {(a, b): str(int(a == b == "1")) for a, b in product("01", repeat=2)}
    nodes = [ProjectionNode(f"equal{i}", inputs, same) for i, inputs in enumerate(keys)]
    level = [n.key for n in nodes]
    while len(level) > 1:
        merged = []
        for i in range(0, len(level) - 1, 2):
            key = f"and{len(nodes)}"
            nodes.append(ProjectionNode(key, tuple(level[i:i+2]), both))
            merged.append(key)
        level = merged + (level[-1:] if len(level) % 2 else [])
    return ProjectionNetwork.compile(axes, nodes, outputs=level, work_limit=work_limit)


def _metrics(network):
    return dict(cells=network.cells, work=network.work, vertices=network.vertices,
                branches=network.branches, fingerprint=network.fingerprint)


def scaling(*, work_limit=10000):
    results = []
    for pairs in (4, 8, 12, 32):
        for grouped in (False, True):
            row = dict(axes=pairs * 2, order="grouped" if grouped else "interleaved",
                       cells=4 * (2 * pairs - 1), limit=work_limit)
            try:
                network = equality_network(pairs, grouped=grouped, work_limit=work_limit)
            except OverflowError:
                row.update(status="limit")
            else:
                if network.cells != row["cells"]:
                    raise AssertionError("unexpected local table size")
                row.update(status="complete", **_metrics(network))
            results.append(row)
    return results


def output_comparison():
    """Same graph and readings. Request the conjunction or each pair's verdict."""
    graph = equality_network(32)
    pairs = ProjectionNetwork.compile(graph.axes, graph.nodes,
                                      outputs=tuple(f"equal{i}" for i in range(32)))
    planned = pairs.plan_independent()
    try:
        graph.plan_independent()
    except OverflowError:
        single = "limit"
    else:
        single = "complete"
    readings = {"a0": 0, "b0": 1}
    return dict(single_plan=single, blocks=len(planned.plans),
                cells=sum(1 << len(p.axes) for p in planned.plans),
                search_states=sum(p.tree_states for p in planned.plans),
                single_pending=len(graph.inspect(readings).pending),
                pairs_pending=len(planned.inspect(readings).pending))


def _networks(plan):
    axes = plan.table.axes
    blocks = {key: tuple(a.key for a in axes[i::2]) for i, key in enumerate(("odd", "even"))}
    local = []
    for view, (key, inputs) in zip(plan.views, blocks.items()):
        labels = {code: _token(view.get(code)) for code in product((0, 1), repeat=len(inputs))}
        local.append(ProjectionNode(key, inputs, labels))
    direct = ProjectionNetwork.compile(axes, local, outputs=tuple(blocks))
    factored = ProjectionNetwork.factor(plan.table, blocks)
    return direct, factored


def _pair(state):
    return tuple(json.loads(state[key]) for key in ("odd", "even"))


def _check_space(plan, direct, factored):
    keys = tuple(a.key for a in direct.axes)
    reference = {bits: plan.run("full", bits.__getitem__)[0] for bits in CODES}
    checked = 0
    for partial in product((0, 1, None), repeat=WIDTH):
        facts = {k: bit for k, bit in zip(keys, partial) if bit is not None}
        left, right = direct.inspect(facts), factored.inspect(facts)
        compatible = [x for x in CODES if all(p is None or p == b for p, b in zip(partial, x))]
        states = {reference[x] for x in compatible}
        expected = next(iter(states)) if len(states) == 1 else None
        actual = None if left.pending else _pair(left.state)
        rebuilt = None if right.pending else tuple(json.loads(right.state["combined"]))
        if actual != expected or rebuilt != expected or left.pending != right.pending:
            raise AssertionError("composition changed a decision or a live axis")
        checked += 1
    return checked


def _block_plan(network, plan, calibration):
    counts = {}
    for axis, cut in zip(network.axes, plan.cuts):
        ones = sum(cut.measure(fields) <= cut.threshold for fields in calibration)
        counts[axis.key] = (len(calibration) - ones, ones)
    return network.plan_independent(counts)


def _run_cases(network, plan, inputs):
    axes = network.axes
    cuts = {axis.key: cut for axis, cut in zip(axes, plan.cuts)}
    app = Lantern(axes, version=network.fingerprint)
    resumed = 0
    audit, histogram = [], Counter()
    for uid, fields in inputs.items():
        calls = []

        def reader(task, axis):
            cut = cuts[axis.key]
            value = int(cut.measure(fields) <= cut.threshold)
            calls.append((axis.key, value))
            return Observation("known", value, uid)

        session = app.session(reader=reader)
        session.ask(Task(uid, (axes[0].key,)), limits=Limits(read_budget=0))
        bound = session.projection_network(network)
        result = bound.advance(read_budget=3)
        spent = result.spent
        if result.status == "read_limit":
            if result.state is not None:
                raise AssertionError("premature publication")
            resumed += 1
            result = bound.advance(read_budget=3)
            spent += result.spent
        if result.status != "settled" or spent != len(calls) or len(dict(calls)) != spent:
            raise AssertionError("unfinished or repeated reads")
        histogram[spent] += 1
        audit.append((uid, calls, _pair(result.state)))
    return audit, resumed, histogram


def _certificate_audit(plan, network, inputs, audit):
    """Post hoc lower bound. No orientation, calibration or policy changes here."""
    keys = tuple(a.key for a in network.axes)
    labels = {x: plan.run("full", x.__getitem__)[0] for x in CODES}
    rows = {}
    for code in CODES:
        # A certificate must distinguish every input with a different output.
        diff = [sum(1 << i for i, (a, b) in enumerate(zip(code, other)) if a != b)
                for other in CODES if labels[code] != labels[other]]
        sizes = {mask: mask.bit_count() for mask in range(1 << WIDTH)
                 if all(mask & delta for delta in diff)}
        floor = min(sizes.values())
        _, old = plan.run("adaptive", code.__getitem__)
        old_mask = sum(1 << i for i in old)
        paid_floor = min(size for mask, size in sizes.items() if (mask & old_mask) == mask)
        observed = {}
        while (key := network.inspect(observed).next_axis) is not None:
            observed[key] = code[keys.index(key)]
        mask = sum(1 << keys.index(k) for k in observed)
        if mask not in sizes or old_mask not in sizes:
            raise AssertionError("trace cannot certify its output")
        rows[code] = (floor, tuple(observed.items()), len(old), paid_floor, (mask & old_mask) == mask)
    savings = Counter()
    total = hits = shorter = old_reducible = same_reductions = 0
    for uid, trace, _ in audit:
        code = tuple(int(c.measure(inputs[uid]) <= c.threshold) for c in plan.cuts)
        floor, expected, previous, paid_floor, subset = rows[code]
        if tuple(trace) != expected:
            raise AssertionError("session did not follow the audited policy")
        total += floor
        hits += len(trace) == floor
        savings[previous - len(trace)] += 1
        shorter += len(trace) < previous
        old_reducible += paid_floor < previous
        same_reductions += subset and len(trace) == paid_floor < previous
    misses = [x for x, (floor, trace, *_) in rows.items() if len(trace) > floor]
    return dict(test_floor=total, test_at_floor=hits, shorter=shorter,
                old_reducible=old_reducible, same_reductions=same_reductions,
                savings=dict(savings), codes_above_floor=len(misses), example=next(iter(misses), None))


def replay(dataset):
    """Use the previous study's fitted rules. The label callback is never called."""
    schema, split, train, calibration, _, inputs, _, removed = _load(dataset)
    plan, mismatch, _ = _fit(schema, train, calibration)
    if any(mismatch.values()) or not plan.table.tree_complete:
        raise AssertionError("invalid reference")
    direct, factored = _networks(plan)
    checked = _check_space(plan, direct, factored)
    protocol = fingerprint((split.fingerprint, plan.table.fingerprint, direct.fingerprint,
                            factored.fingerprint, "cost-then-order", (3, 3)))
    planned = _block_plan(direct, plan, calibration)
    audit, resumed, histogram = _run_cases(direct, plan, inputs)
    extra, restarted, planned_histogram = _run_cases(planned, plan, inputs)
    baseline = {uid: pair for uid, _, pair in audit}
    scheduled = {uid: pair for uid, _, pair in extra}
    adaptive = differences = plan_differences = 0
    for uid, fields in inputs.items():
        def bit(cut):
            return int(cut.measure(fields) <= cut.threshold)

        full, _ = plan.run("full", lambda i: bit(plan.cuts[i]))
        old, trace = plan.run("adaptive", lambda i: bit(plan.cuts[i]))
        differences += int(full != baseline[uid] or old != baseline[uid])
        plan_differences += int(full != scheduled[uid] or old != scheduled[uid])
        adaptive += len(trace)
    followup = dict(fingerprint=planned.fingerprint, replay_digest=fingerprint(extra),
                    reads=sum(k * n for k, n in planned_histogram.items()), resumed=restarted,
                    histogram=dict(planned_histogram), differences=plan_differences,
                    model_expected_cost=float(planned.expected_cost),
                    cells=sum(1 << len(p.axes) for p in planned.plans),
                    search_states=sum(p.tree_states for p in planned.plans))
    return dict(dataset=dataset, protocol=protocol, replay_digest=fingerprint(audit),
                removed=removed, samples=len(inputs), partial_checked=checked, resumed=resumed,
                differences=differences, full_reads=WIDTH * len(inputs), adaptive_reads=adaptive,
                network_reads=sum(k * n for k, n in histogram.items()), histogram=dict(histogram),
                direct=_metrics(direct), factored=_metrics(factored), independent=followup,
                certificates=_certificate_audit(plan, planned, inputs, extra),
                summary_classes={n.key: len(set(n.rows.values())) for n in factored.nodes
                                 if n.key not in factored.outputs})


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dataset", choices=tuple(DATASETS))
    mode.add_argument("--scaling-only", action="store_true")
    options = parser.parse_args()
    if not options.dataset:
        print(json.dumps({"scaling": scaling(), "outputs": output_comparison()}))
    if not options.scaling_only:
        for item in (options.dataset,) if options.dataset else DATASETS:
            print(json.dumps(replay(item)))
