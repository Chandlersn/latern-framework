"""Check order invariance, changes of range and a hidden instrument offset."""

from collections import Counter
from dataclasses import asdict
from itertools import permutations, product
import json

from lantern.studies.paths import PAGES, RESULTS, TEMPLATES
from lantern.discrete.bounds import Monotone
from lantern.discrete.calibration import Calibrator, OFFSET, OFFSETS, alternatives
from lantern.studies.publishing.cycle_report import _rule
from lantern.discovery import Model
from lantern.discrete.field_plan import FieldPlan
from lantern.studies.lever import LEVER, lever_split
from lantern.theory import Principle


MONOTONICITY = Principle(
    "monotone", "静力学与偏序",
    "若左侧重量和力臂均不减，右侧两者均不增，倾向不会向右移动。",
    "同一台理想天平，各读数为正，装置条件不变。结果按右倾、平衡、左倾排序。",
    "已知一个样本左倾，任何更偏向左方的摆放也应左倾。右倾有对称的预期。",
    "比较条件满足而倾向逆转时，需检查装置变化、数据和单调性前提。",
    "https://openstax.org/books/university-physics-volume-1/pages/12-1-conditions-for-static-equilibrium")


def frozen_lever():
    report = json.loads((RESULTS / "cycle_results.json").read_text(encoding="utf-8"))
    base = report[0]["splits"][0]
    rules = tuple(_rule(p) for p in base["audit"]["final"]["rules"])
    train, dev, test = lever_split()
    model = Model(train, rules, base["limits"]["budget"],
                  max_fields=base["limits"]["max_fields"], schema=LEVER)
    return model, train + dev + test


def simulate(point, actual):
    """Simulated observation under an imposed extra torque, not a UCI label."""
    load, arm, other, distance = point
    left, right = load*arm + actual, other*distance
    return "L" if left > right else ("R" if right > left else "B")


def check_orders(plan, rows):
    orders = tuple(permutations(plan.domains))
    paths = [Counter() for _ in orders]
    shortest, chosen, offsets, ambiguity = Counter(), Counter(), Counter(), Counter()
    detail = {}
    for row in rows:
        fields = row.fields
        proof = plan.audit(fields, minimize=True)
        minimum = len(proof.minimum_sets[0])
        result = plan.read(fields.get)
        if proof.conclusion != row.label or result.conclusion != row.label:
            raise ValueError("冻结模型与原始记录不一致")
        shortest[minimum] += 1
        chosen[len(result.trace)] += 1
        lengths = []
        for i, order in enumerate(orders):
            evidence = {}
            for key in order:
                evidence[key] = fields[key]
                prediction = plan.audit(evidence).conclusion
                if prediction is not None:
                    break
            if prediction != row.label:
                raise ValueError("改变顺序后结论不一致")
            paths[i][len(evidence)] += 1
            lengths.append(len(evidence))
        point = tuple(fields[k] for k in LEVER)
        possible = alternatives(point)
        ambiguity[len(possible)] += 1
        for b in OFFSETS:
            offsets[b] += simulate(point, b) != row.label
        detail["".join(map(str, point))] = {
            "label": row.label, "three": lengths.count(3), "minimum": proof.minimum_sets,
            "policy": [k for k, _ in result.trace], "possible": possible,
        }
    return {"points": len(rows), "orders": len(orders), "runs": len(rows)*len(orders),
            "shortest": dict(shortest), "adaptive": dict(chosen),
            "paths": [{"order": order, "reads": dict(counts)} for order, counts in zip(orders, paths)],
            "outcome_counts": dict(ambiguity), "errors_if_offset_ignored": dict(offsets)}, detail


def compare_routes(plan, replay):
    train, _, test = lever_split()
    source = {r.uid: r for r in train}
    paths = {"original": train, "reverse": train[::-1],
             "by_left": sorted(train, key=lambda r: (r.fields["左重"], r.fields["左距"],
                                                     -r.fields["右重"], -r.fields["右距"]))}
    curve, completed = {}, {}
    for name, order in paths.items():
        curve[name] = []
        for size in (0, 25, 75, 150, 250, len(train)):
            rule = Monotone(order[:size], increasing=("左重", "左距"), decreasing=("右重", "右距"),
                            labels=("R", "B", "L"), basis=MONOTONICITY)
            bounds = {r.uid: rule.bound(r.fields) for r in test}
            curve[name].append([size, sum(b.conclusion is not None for b in bounds.values())])
        completed[name] = bounds
    bounds = completed["original"]
    equal = all(all(b.possible == run[uid].possible for uid, b in bounds.items())
                for run in completed.values())
    counts, common_errors = Counter(), Counter()
    for r in test:
        b = bounds[r.uid]
        values = tuple(r.fields[k] for k in LEVER)
        key = "".join(map(str, values))
        replay[key]["bound"] = asdict(b)
        replay[key]["evidence"] = [
            {"uid": uid, "point": [source[uid].fields[k] for k in LEVER], "label": source[uid].label}
            for uid in (b.lower_witness, b.upper_witness) if uid is not None]
        replay[key]["simulation"] = {s: simulate(values, s) for s in range(-3, 4)}
        counts["test"] += 1
        if b.conclusion is None:
            counts["undecided"] += 1
            continue
        counts["decided"] += 1
        physics = plan.audit(r.fields).conclusion
        counts["agreed"] += b.conclusion == physics
        counts["correct"] += b.conclusion == r.label
        for bias in OFFSETS:
            common_errors[bias] += b.conclusion == physics != simulate(values, bias)
    return {"basis": asdict(MONOTONICITY), "curve": curve, "same_sets": equal,
            "counts": dict(counts), "shared_errors": dict(common_errors)}


def change_range(original, expanded):
    """Apply a newly supplied range to the exact evidence an old plan acquired."""
    counts = Counter()
    for point in product(*expanded.domains.values()):
        fields = dict(zip(expanded.domains, point))
        if fields["右距"] in original.domains["右距"]:
            continue
        counts["new_cases"] += 1
        prior = original.read(fields.get)
        if prior.status == "outside":
            counts["detected_on_read"] += 1
            continue
        counts["skipped"] += 1
        truth = simulate(point, 0)
        counts["silent_errors"] += prior.conclusion != truth
        known = dict(prior.trace)
        audit = expanded.audit(known)
        follow = expanded.read(fields.get, known=known, budget=1)
        if follow.conclusion != truth or bool(follow.trace) != (audit.status == "unresolved"):
            raise ValueError("新范围下的追问与完整复算不一致")
        counts["extra_reads"] += len(follow.trace)
        counts["still_sufficient"] += not follow.trace
        counts["correct_after_check"] += follow.conclusion == truth
    example = {"左重": 5, "左距": 4, "右重": 2}
    return {"observed": example, "before": asdict(original.audit(example)),
            "after": asdict(expanded.audit(example)), "counts": dict(counts)}


def calibration():
    planner = Calibrator()
    examples, forced = {}, []
    for actual in range(-3, 4):
        def observe(point):
            return simulate(point, actual)
        run = planner.run(observe)
        examples[actual] = {"status": run.status, "estimate": run.estimate,
                            "trace": [asdict(p) for p in run.trace]}
        for start in OFFSETS:
            other = planner.run(observe, first=start)
            forced.append({"actual": actual, "first": start, "count": len(other.trace),
                           "status": other.status, "estimate": other.estimate})
    return {"basis": asdict(OFFSET), "offsets": OFFSETS, "examples": examples, "forced": forced}


def run():
    model, rows = frozen_lever()
    domains = {k: range(1, 6) for k in LEVER}
    original = FieldPlan(model, domains)
    expanded = FieldPlan(model, {**domains, "右距": range(1, 13)})
    orders, replay = check_orders(original, rows)
    return {"orders": orders, "routes": compare_routes(original, replay),
            "changed_range": change_range(original, expanded),
            "calibration": calibration()}, replay


def render(report, replay):
    data = {"examples": report["calibration"]["examples"], "routes": report["routes"],
            "rows": {k: v for k, v in replay.items() if "bound" in v}}
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    return (TEMPLATES / "audit.template.html").read_text(encoding="utf-8").replace("<!--AUDIT-->", payload)


if __name__ == "__main__":
    report, replay = run()
    (RESULTS / "audit_results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
    print("提问顺序", {k: v for k, v in report["orders"].items() if k != "paths"})
    print("改变范围", report["changed_range"]["counts"])
    print("校准", [(b, x["status"], x["estimate"]) for b, x in report["calibration"]["examples"].items()])
    target = PAGES / "lantern-audit.html"
    target.parent.mkdir(exist_ok=True)
    target.write_text(render(report, replay), encoding="utf-8")
    print(target)
