"""Select on validation only, then audit two fixed choices on held-out records."""

from collections import Counter
from dataclasses import asdict
import json

from lantern.studies.paths import PAGES, RESULTS, TEMPLATES
from lantern.examples.demo import AXES
from lantern.studies.intersection import SIGNS, SYMMETRY_SCHEMA, samples
from lantern.studies.reserve import FLOWER_SCHEMA, SEED_SCHEMA, flower_records, folds, seed_records
from lantern.discrete.selection import balance
from lantern.studies.study import INITIAL, METRIC_SCHEMA, TICKET_SCHEMA, penguins, tickets
from lantern.theory import hypotheses


LOSSES = (0, 5)


def evaluate(train, dev, test, schema, initial=(), *, max_axes=4, budget=3, max_fields=2):
    train, dev, test = tuple(train), tuple(dev), tuple(test)
    if not test or len({r.uid for r in train + dev + test}) != len(train) + len(dev) + len(test):
        raise ValueError("测试样本应非空，三组编号必须独立")
    result = balance(train, dev, schema, initial, max_axes=max_axes,
                     budget=budget, max_fields=max_fields)
    chosen = {pp: result.choose(loss_pp=pp) for pp in LOSSES}
    frontier = {level.dimensions for level in result.frontier}
    index = {rule: i for i, rule in enumerate(result.candidates)}
    questions = ({p: a.question for p, a in zip(INITIAL, AXES)} if schema == TICKET_SCHEMA else {})
    levels = [
        {"dimensions": level.dimensions, "frontier": level.dimensions in frontier,
         "evaluated": level.evaluated, "rules": [index[p] for p in level.model.projections],
         "validation": asdict(level.validation)}
        for level in result.levels
    ]
    return {
        "limits": {"axes": max_axes, "questions": budget, "fields": max_fields},
        "train_n": len(train),
        "pool": [{"question": questions.get(p, p.question), **asdict(p)} for p in result.candidates],
        "levels": levels,
        "tests": [{"loss_pp": pp, "dimensions": level.dimensions,
                   "score": asdict(level.model.score(test))} for pp, level in chosen.items()],
    }


def study(name, schema, splits, **kwargs):
    splits = [evaluate(*split, schema, **kwargs) for split in splits]
    totals = []
    for i, loss in enumerate(LOSSES):
        scores = Counter()
        sizes = []
        for split in splits:
            test = split["tests"][i]
            scores.update(test["score"])
            sizes.append(test["dimensions"])
        totals.append({"loss_pp": loss, "dimensions": sizes, "score": dict(scores)})
    return {"name": name, "goal": schema.goal, "evidence": schema.evidence,
            "design": [asdict(h) for h in hypotheses(schema)],
            "splits": splits, "totals": totals}


def run():
    directions = (samples("train", (-4, -2, 2, 4), (-3, -1, 1, 3)),
                  samples("dev", (-8, -6, 6, 8), (-4, -2, 2, 4)),
                  samples("test", (-7, -5, 5, 7), (-6, -5, 5, 6)))
    return [
        study("面票", TICKET_SCHEMA, [(tickets(2022), tickets(2023), tickets(2024))],
              initial=INITIAL, max_axes=5, max_fields=4),
        study("力与位移", SYMMETRY_SCHEMA, [directions], initial=SIGNS, budget=2, max_axes=3),
        study("企鹅", METRIC_SCHEMA, [(penguins(2007), penguins(2008), penguins(2009))]),
        study("鸢尾花", FLOWER_SCHEMA, folds(flower_records())),
        study("小麦", SEED_SCHEMA, folds(seed_records())),
    ]


def render(data):
    # The adjustable display has no test scores, even in its embedded data.
    view = [{"name": row["name"], "goal": row["goal"],
             "splits": [{k: v for k, v in split.items() if k != "tests"}
                        for split in row["splits"]]} for row in data]
    payload = json.dumps(view, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    template = TEMPLATES / "balance.template.html"
    return template.read_text(encoding="utf-8").replace("<!--BALANCE-->", payload)


if __name__ == "__main__":
    report = run()
    for row in report:
        print(row["name"])
        for case in row["totals"]:
            score = case["score"]
            print("  允许损失", case["loss_pp"], "个百分点，维度", case["dimensions"],
                  "测试", f"{score['correct']}/{score['total']}",
                  "提问", score["questions"], "读取", score["fields"])
    (RESULTS / "balance_results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
    target = PAGES / "lantern-balance.html"
    target.parent.mkdir(exist_ok=True)
    target.write_text(render(report), encoding="utf-8")
    print(target)
