"""Replay frozen selections, using the original training records for every vote."""

from collections import Counter
from dataclasses import asdict
import json

from lantern.studies.paths import PAGES, RESULTS, TEMPLATES
from lantern.discovery import Model, Projection
from lantern.discrete.field_plan import FieldPlan
from lantern.studies.lever import LEVER, lever_split
from lantern.theory import Moment


STAGES = ("raw", "first", "final")


def _rule(record):
    def operand(value):
        return Moment(**value) if isinstance(value, dict) else value
    return Projection(record["op"], operand(record["left"]), operand(record["right"]),
                      record["threshold"])


def replay(split):
    train, dev, test = lever_split()
    rows, stages = {}, []
    for kind, records in (("训练", train), ("验证", dev), ("测试", test)):
        for row in records:
            key = "".join(str(row.fields[name]) for name in LEVER)
            rows[key] = [kind, row.label]
    for key in STAGES:
        choice = split["audit"][key]
        model = Model(train, [_rule(p) for p in choice["rules"]], split["limits"]["budget"],
                      max_fields=split["limits"]["max_fields"], schema=LEVER)
        if asdict(model.score(test)) != choice["test"] or asdict(model.score(dev)) != choice["validation"]:
            raise ValueError("回放与原记录不符，请核查训练数据与规则")
        for row in train + dev + test:
            code = "".join(str(row.fields[name]) for name in LEVER)
            prediction = model.predict(row.fields)
            path = [[model.projections.index(p), answer] for p, answer in prediction.trace]
            rows[code].append([prediction.majority, path])
        stages.append({"questions": choice["questions"], "test": choice["test"]})
    # Compile only the frozen final model. The UCI specification supplies
    # four ranges, without using the frequencies or answers of the test split.
    plan = FieldPlan(model, {key: range(1, 6) for key in LEVER})
    counts, held = Counter(), Counter()
    for code, row in rows.items():
        fields = dict(zip(LEVER, map(int, code)))
        answer = plan.read(fields.get)
        if answer.conclusion is None or answer.conclusion != row[-1][0]:
            raise ValueError("按需读取与完整判断不一致")
        row.append([name for name, _ in answer.trace])
        counts[len(answer.trace)] += 1
        if row[0] == "测试":
            held[len(answer.trace)] += 1
    curve = []
    for budget in range(len(LEVER)+1):
        root = plan.space.decide({}, budget)
        curve.append({"max_fields": budget, "possible_agreement": round((1-root.risk_after)*plan.size),
                      "reads": round(root.expected_cost*plan.size)})
    costs = {"size": plan.size, "forced_agreement": curve,
             "full_grid": dict(counts), "held_out": dict(held),
             "test_reads": sum(k*v for k, v in held.items())}
    return {"rows": rows, "stages": stages, "costs": costs}


def render(report, replayed=None):
    data = replayed if replayed is not None else replay(report[0]["splits"][0])
    data = {**data, "controls": report[0]["totals"]}
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    return (TEMPLATES / "cycle.template.html").read_text(encoding="utf-8").replace("<!--REPLAY-->", payload)


def write_page(report):
    data = replay(report[0]["splits"][0])
    (RESULTS / "field_costs.json").write_text(
        json.dumps(data["costs"], ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
    target = PAGES / "lantern-cycles.html"
    target.parent.mkdir(exist_ok=True)
    target.write_text(render(report, data), encoding="utf-8")
    print(target)


if __name__ == "__main__":
    write_page(json.loads((RESULTS / "cycle_results.json").read_text(encoding="utf-8")))
