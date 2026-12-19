"""An exact factorial demonstration of intersection without marginal prediction."""

from collections import Counter, defaultdict
from dataclasses import asdict, replace
from itertools import product
from pathlib import Path
import json

from .discovery import Projection, Record, discover
from .theory import Field, Schema, hypotheses


FORCE, SHIFT = "恒力分量", "位移分量"
FRAME = "物体甲，同一过程，向右为正的 x 轴"
WORK_SCHEMA = Schema("这一个恒力是否做正功",
                     "lantern/intersection.py · samples，一维理想情形的全因子枚举", {
    FORCE: Field("N", "constant_force_x", FRAME),
    SHIFT: Field("m", "displacement_x", FRAME),
}, {"observed": "以两个原始分量各自的方向为判断基线。",
    "work": "同一过程中的力和位移均带方向。功的符号应能区分同向与反向。"})
SYMMETRY_SCHEMA = replace(WORK_SCHEMA, links={
    "observed": WORK_SCHEMA.links["observed"],
    "orientation": "功是标量。把同一过程改用相反的坐标正向来描述，判定应当相同。"})
SIGNS = tuple(Projection("cut", name, threshold=0) for name in (FORCE, SHIFT))


def samples(group, forces, shifts, *, control=False):
    """Independently vary signed quantities. No multiplication in the label oracle."""
    rows = []
    for f, x in product(forces, shifts):
        positive = (f > 0 and x > 0) or (f < 0 and x < 0)
        labels = ("甲", "乙") if control else ("正功" if positive else "非正功",)
        for label in labels:
            rows.append(Record(f"{group}-{len(rows)}", {FORCE: f, SHIFT: x}, label))
    return rows


def intersections(rows, left, right):
    """Descriptive contingency table, never used to select a hypothesis."""
    cells = defaultdict(Counter)
    a, b = Counter(), Counter()
    left_labels, right_labels = defaultdict(Counter), defaultdict(Counter)
    seen = set()
    for r in rows:
        if r.uid in seen:
            raise ValueError("同一编号只能贡献一次联合观测")
        seen.add(r.uid)
        u, v = left.read(r.fields), right.read(r.fields)
        if u is None or v is None:
            raise ValueError("两条轴需在同一记录上同时可观测")
        a[u] += 1
        b[v] += 1
        cells[u, v][r.label] += 1
        left_labels[u][r.label] += 1
        right_labels[v][r.label] += 1
    n = len(seen)
    if len(a) < 2 or len(b) < 2:
        raise ValueError("两条轴均应有变化")
    counts = []
    for u, v in product(sorted(a), sorted(b)):
        labels = cells.get((u, v), {})
        size = sum(labels.values())
        counts.append({"left": u, "right": v, "labels": dict(labels), "n": size,
                       "factorizes": size*n == a[u]*b[v]})
    return {"total": n, "left": dict(a), "right": dict(b), "cells": counts,
            "best_counts": {name: sum(max(c.values()) for c in groups.values())
                            for name, groups in (("left", left_labels),
                                                 ("right", right_labels), ("joint", cells))},
            "empirically_independent": all(c["factorizes"] for c in counts)}


def direction_axis():
    relation, = (h for h in hypotheses(SYMMETRY_SCHEMA) if h.right)
    return Projection(*relation.key)


def direction_groups():
    """No records, outcome mapping or formula are available at this point."""
    axis = direction_axis()
    groups = defaultdict(list)
    for f, x in product((1, -1), repeat=2):
        groups[axis.read({FORCE: f, SHIFT: x})].append([f, x])
    return dict(groups)


def dependence(rows):
    """Compare pairwise and mutual independence by exact counts on the same rows."""
    axes = (*SIGNS, direction_axis())
    names = ("force", "displacement", "relation")
    rows = tuple(rows)
    pairs = {names[i] + "_" + names[j]: intersections(rows, axes[i], axes[j])["empirically_independent"]
             for i, j in ((0, 1), (0, 2), (1, 2))}
    values = [tuple(p.read(r.fields) for p in axes) for r in rows]
    counts = Counter(values)
    n = len(rows)
    freq = [Counter(v[i] for v in values) for i in range(len(axes))]
    table = []
    for u, v, w in product(*freq):
        expected_num = freq[0][u]*freq[1][v]*freq[2][w]
        observed = counts[u, v, w]
        table.append({"answers": [u, v, w], "observed": observed,
                      "expected_if_independent": expected_num / (n*n),
                      "factorizes": observed*n*n == expected_num})
    return {"pairwise": pairs, "mutual": all(t["factorizes"] for t in table), "cells": table}


def run():
    groups = direction_groups()
    design = [asdict(h) for h in hypotheses(SYMMETRY_SCHEMA)]
    formula = [asdict(h) for h in hypotheses(WORK_SCHEMA) if h.right]
    train_grid = (-4, -2, 2, 4), (-3, -1, 1, 3)
    valid_grid = (-8, -6, 6, 8), (-4, -2, 2, 4)
    train = samples("train", *train_grid)
    valid = samples("dev", *valid_grid)
    forces, shifts = (-7, -5, 5, 7), (-6, -5, 5, 6)
    test = samples("test", forces, shifts)
    experiments = {}
    for name, budget, fields, schema, relations in (
        ("单问原始方向", 1, 2, SYMMETRY_SCHEMA, False),
        ("分别问两个方向", 2, 2, SYMMETRY_SCHEMA, False),
        ("单问允许交叉", 1, 2, WORK_SCHEMA, True),
        ("单问仅用坐标对称性", 1, 2, SYMMETRY_SCHEMA, True),
        ("单问只读一项", 1, 1, SYMMETRY_SCHEMA, True),
    ):
        result = discover(train, valid, schema, SIGNS, budget=budget, max_fields=fields,
                          relations=relations, max_new=1)
        experiments[name] = {
            "budget": budget, "max_fields": fields,
            "added": [asdict(p) for p in result.model.projections[len(SIGNS):]],
            "validation": asdict(result.model.score(valid)),
            "test": asdict(result.model.score(test)),
        }
    # Same joint support, outcome varies independently inside every cell.
    # Deliberately corrupt the labels of the same task, leaving hypotheses fixed.
    negative = discover(
        samples("null-a", *train_grid, control=True),
        samples("null-b", *valid_grid, control=True),
        SYMMETRY_SCHEMA, SIGNS, budget=1, max_fields=2, max_new=1)
    null_test = samples("null-test", forces, shifts, control=True)
    return {"design": design, "formula_reference": formula, "groups": groups,
            "contingency": intersections(test, *SIGNS), "dependence": dependence(test),
            "control": intersections(null_test, *SIGNS),
            "experiments": experiments, "control_new_axes": sum(len(r.accepted) for r in negative.rounds),
            "control_trials": sum(len(r.trials) for r in negative.rounds),
            "control_candidates": [c.rule.op for r in negative.rounds for c in r.candidates],
            "control_test": asdict(negative.model.score(null_test))}


def render(data):
    template = Path(__file__).with_name("intersection.template.html")
    payload = json.dumps(data, ensure_ascii=False).replace("<", r"\u003c")
    return template.read_text(encoding="utf-8").replace("<!--EXPERIMENT-->", payload)


if __name__ == "__main__":
    data = run()
    Path(__file__).with_name("intersection.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
    target = Path(__file__).resolve().parent.parent / "work" / "lantern-intersection.html"
    target.parent.mkdir(exist_ok=True)
    target.write_text(render(data), encoding="utf-8")
    print("等权样本的四个交叉格", data["contingency"]["cells"])
    print("两两独立", data["dependence"]["pairwise"], "共同独立", data["dependence"]["mutual"])
    for name, info in data["experiments"].items():
        s = info["test"]
        print(name, f"{s['correct']}/{s['total']}", info["added"])
    print("对照标记通过验证的新维度数", data["control_new_axes"])
    print(target)
