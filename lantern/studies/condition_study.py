"""Measure how many recorded conditions are needed to preserve a relation."""

from argparse import ArgumentParser
from collections import defaultdict
from hashlib import sha256
import json

from lantern.studies.paths import PROTOCOLS
from lantern.framework import RiskTable, reduce_conditions
from lantern.studies.interaction_study import run


PROTOCOL = "7c50d2a1f7c9205a7778b45ec8f0912792a1b4d626ead3342c92bbf6a857597e"
DATASETS = ("htru2", "rice", "bean", "wine", "magic", "digits", "banknote", "robot", "satellite")
OBJECTIVES = ("exact", "sign", "validated")


def _cell(cuts, row):
    index = 0
    for cut in cuts:
        value = cut.projection.measure(row.fields)
        index = 2*index + int(value > cut.threshold)
    return index


def _test_relation(table, reduction, rows):
    counts = [0] * len(table.fit_counts)
    errors = [0] * len(table.fit_counts)
    for vote, row in rows:
        index = _cell(table.cuts, row)
        counts[index] += 1
        errors[index] += int(vote != row.label)
    unsupported = tuple(i for i, n in enumerate(counts) if n < reduction.min_support)
    if unsupported:
        return counts, errors, None, unsupported
    test = RiskTable(table.cuts, tuple(counts), tuple(errors),
                     tuple(counts), tuple(errors), (), 0.)
    axis = test.relation("fit")
    for question in reduction.projected:
        axis = axis.project(question)
    return counts, errors, axis, ()


def _depth(node, outcome):
    if node.condition is None:
        return 0
    for bit, child in node.children:
        if outcome in child.outcomes:
            return 1 + _depth(child, outcome)
    return 0


def _evaluate(table, reduction, rows):
    counts, errors, axis, unsupported = _test_relation(table, reduction, rows)
    if axis is None:
        return dict(test_supported=False, unsupported=len(unsupported),
                    test_rows=len(rows), merged_conflicts=None)
    observed = tuple(-1 if value < 0 else 1 if value > 0 else 0 for value in axis._exact)
    expected = tuple(x.fit_sign for x in reduction.outcomes)
    groups = []
    for group in reduction.groups:
        signs = {observed[i] for i in group.outcomes}
        groups.append(dict(outcomes=len(group.outcomes),
                           merged=len(group.outcomes) > 1,
                           direction_conflict=len(signs) > 1,
                           zero=0 in signs))
    test_weight = len(rows) or 1
    depths = []
    for _, row in rows:
        full = _cell(table.cuts, row)
        bits = tuple((full >> (len(table.cuts)-i-1)) & 1
                     for i, cut in enumerate(table.cuts) if cut.question in reduction.all_conditions)
        outcome = 0
        for bit in bits:
            outcome = 2*outcome + bit
        depths.append(_depth(reduction.tree, outcome))
    return dict(
        test_supported=True,
        unsupported=0,
        test_rows=len(rows),
        fit_direction_conflicts=sum(a != b for a, b in zip(expected, observed)),
        merged_leaves=sum(g["merged"] for g in groups),
        merged_direction_conflicts=sum(g["direction_conflict"] for g in groups),
        merged_zero_leaves=sum(g["zero"] for g in groups if g["merged"]),
        groups=len(groups),
        fixed_average_test=len(reduction.retained),
        adaptive_average_test=sum(depths)/test_weight,
        test_relation=tuple(float(x) for x in axis._exact),
    )


def summarize(dataset, *, phase="after", max_order=4):
    meta, cases, held = run(dataset, max_order=max_order)
    by_path = defaultdict(list)
    for case, row in zip(cases, held, strict=True):
        vote, _, _, paths, before, after = case
        item = before if phase == "before" else after
        if item is None or item.phase is None:
            continue
        table = item.tables.get("order_3")
        if table is not None and len(table.cuts) == 3:
            by_path[paths[0 if phase == "before" else 1]].append((vote, row, table))
    report = []
    for path, items in by_path.items():
        table = items[0][2]
        rows = [(vote, row) for vote, row, _ in items]
        for question in (cut.question for cut in table.cuts):
            for objective in OBJECTIVES:
                reduction = reduce_conditions(table, projected=(question,),
                                              objective=objective, min_support=4)
                report.append(dict(
                    objective=objective, projected=question, path_rows=len(rows),
                    status=reduction.status, retained=reduction.retained,
                    omitted=reduction.omitted, groups=len(reduction.groups),
                    fixed_average=reduction.fixed_average,
                    adaptive_average=reduction.adaptive_average,
                    candidates=reduction.candidates,
                    validation_conflicts=len(reduction.validation_conflicts),
                    test=_evaluate(table, reduction, rows),
                ))
    return dict(dataset=dataset, phase=phase, meta=meta,
                paths=len(by_path), relations=len(report), relations_detail=report)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("before", "after"), default="after")
    args = parser.parse_args()
    raw = (PROTOCOLS / "CONDITIONS_PROTOCOL.md").read_text(encoding="utf8")
    if sha256(raw.encode()).hexdigest() != PROTOCOL:
        raise SystemExit("条件精简检验约定已变化")
    for dataset in DATASETS:
        print(json.dumps(summarize(dataset, phase=args.phase), ensure_ascii=False))


if __name__ == "__main__":
    main()
