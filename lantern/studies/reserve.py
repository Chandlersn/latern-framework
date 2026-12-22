"""Separate follow-up experiment. Frozen two-field policies may request one extra field."""

from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path
import argparse
import csv
import json
import random

from lantern.studies.paths import DATA_DIR
from lantern.discovery import Record, discover
from lantern.discrete.reopen import Reopened, read_fields
from lantern.studies.study import METRIC_SCHEMA, penguins
from lantern.theory import Field, Schema, hypotheses


IRIS = DATA_DIR / "bezdekIris.data"
SEEDS = IRIS.with_name("seeds_dataset.txt")
FLOWER_SCHEMA = Schema("区分鸢尾花种类", "https://archive.ics.uci.edu/dataset/53/iris", {
    organ + axis: Field("cm", role, organ) for organ in ("萼片", "花瓣")
    for axis, role in (("长", "longitudinal"), ("宽", "transverse"))
}, {"observed": "用花器官的直接尺寸建立分类基线。",
    "shape": "检验花瓣或萼片自身的狭长程度能否补充绝对尺寸。"})
SEED_SCHEMA = Schema("区分小麦品种", "https://archive.ics.uci.edu/dataset/236/seeds", {
    "面积": Field("area", "outline_area", "籽粒"), "周长": Field("length", "outline_perimeter", "籽粒"),
    "粒长": Field("length", "longitudinal", "籽粒"), "粒宽": Field("length", "transverse", "籽粒"),
    "不对称系数": Field("coefficient", "shape_index", "籽粒"),
    "沟长": Field("length", "longitudinal", "腹沟"),
}, {"observed": "以实测籽粒大小和形状特征建立品种分类基线。",
    "shape": "不同品种的籽粒可能有不同的狭长程度。",
    "outline": "相同面积的籽粒轮廓可能不同，检验紧实度能否补充大小。"})


def flower_records():
    with IRIS.open(encoding="utf-8", newline="") as f:
        for i, row in enumerate(csv.reader(f), 1):
            if row:
                yield Record(f"iris-{i}", dict(zip(FLOWER_SCHEMA, map(float, row[:4]))), row[4])


def seed_records():
    with SEEDS.open(encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            if line.strip():
                row = line.split()
                # Compactness already combines area and perimeter. Exclude it so
                # a pre-computed relation doesn't get counted as one raw reading.
                measurements = [float(row[j]) for j in (0, 1, 3, 4, 5, 6)]
                yield Record(f"seed-{i}", dict(zip(SEED_SCHEMA, measurements)), row[7])


def folds(records):
    """Seeded, class-balanced groups. Identical measurements stay together."""
    grouped = defaultdict(list)
    for row in records:
        grouped[tuple(sorted(row.fields.items()))].append(row)
    rng = random.Random(20261219)
    parts = [[] for _ in range(5)]
    counts = [Counter() for _ in parts]
    groups = list(grouped.values())
    rng.shuffle(groups)
    for group in sorted(groups, key=lambda g: -len(g)):
        label = group[0].label
        j = min(range(len(parts)), key=lambda k: (counts[k][label], len(parts[k]), k))
        parts[j].extend(group)
        counts[j].update(row.label for row in group)
    for i in range(5):
        dev = (i+1) % 5
        train = [r for k, part in enumerate(parts) if k not in {i, dev} for r in part]
        yield train, parts[dev], parts[i]


def evaluate_split(train, dev, test, schema):
    train, dev, test = tuple(train), tuple(dev), tuple(test)
    if len({r.uid for r in train + dev + test}) != len(train) + len(dev) + len(test):
        raise ValueError("训练、验证与测试样本编号必须独立")
    short = discover(train, dev, schema, max_fields=2).model
    full = discover(train, dev, schema, max_fields=3).model
    single = discover(train, dev, schema, relations=False, max_fields=2).model
    reopened = Reopened(short, train, dev, schema)
    modes = {"single": (single, 0), "two": (short, 0),
             "reserve": (short, 1), "three": (full, 0)}
    scores = {name: Counter(n=len(test), correct=0, fields=0, questions=0, unsupported=0)
              for name in modes}
    changes = Counter(extra=0, fixed=0, harmed=0)
    growth = Counter(extra=0, fixed=0, harmed=0)
    scores["reopen"] = Counter(n=len(test), correct=0, fields=0, questions=0, unsupported=0)
    checks = []
    for row in test:
        correct, predictions = {}, {}
        for name, (model, reserve) in modes.items():
            pred = model.predict(row.fields, reserve=reserve)
            predictions[name] = pred
            count = len(read_fields(pred.trace))
            correct[name] = pred.majority == row.label
            scores[name].update(correct=int(correct[name]), fields=count, questions=len(pred.trace),
                                unsupported=int(not pred.decision.votes))
            if name == "reserve":
                changes["extra"] += count > 2
        previous_count = len(read_fields(predictions["reserve"].trace))
        changes["fixed"] += correct["reserve"] and not correct["two"]
        changes["harmed"] += not correct["reserve"] and correct["two"]
        pred = reopened.preview(row.fields)
        count = len(read_fields(pred.trace))
        success = pred.majority == row.label
        scores["reopen"].update(correct=int(success), fields=count, questions=len(pred.trace),
                                unsupported=int(not pred.decision.votes))
        growth["extra"] += count > previous_count
        growth["fixed"] += success and not correct["reserve"]
        growth["harmed"] += not success and correct["reserve"]
        if count > 2:
            checks.append({"uid": row.uid, "label": row.label,
                           "original": predictions["two"].majority,
                           "reserve": predictions["reserve"].majority, "preview": pred.majority,
                           "observed": {k: row.fields[k] for k in sorted(read_fields(pred.trace))},
                           "queries": [(p.question, value) for p, value in pred.trace]})
    return {"scores": scores, "changes": changes,
            "reopen_changes": growth, "checks": checks,
            "reviews": [{"path": [(p.question, v) for p, v in review.path],
                         "new": review.rule.question, "train_n": review.train_n,
                         "principle": review.basis.principle.key,
                         "validation_n": review.validation_n, "net": review.validation_net,
                         "trial_only": review.trial_only} for review in reopened.reviews],
            "axes": {k: [p.question for p in m.projections] for k, (m, _) in modes.items()}}


def cross_validate(records, schema):
    runs = [evaluate_split(*parts, schema) for parts in folds(records)]
    totals = {k: Counter() for k in runs[0]["scores"]}
    changes = Counter()
    growth = Counter()
    for fold in runs:
        changes.update(fold["changes"])
        growth.update(fold["reopen_changes"])
        for k, c in fold["scores"].items():
            totals[k].update(c)
    return {"scores": totals, "changes": changes, "reopen_changes": growth, "folds": runs}


def run():
    results = {
        "penguins_followup": evaluate_split(penguins(2007), penguins(2008),
                                            penguins(2009), METRIC_SCHEMA),
        "iris": cross_validate(flower_records(), FLOWER_SCHEMA),
        "seeds": cross_validate(seed_records(), SEED_SCHEMA),
    }
    for key, schema in (("penguins_followup", METRIC_SCHEMA), ("iris", FLOWER_SCHEMA),
                        ("seeds", SEED_SCHEMA)):
        results[key]["design"] = [asdict(h) for h in hypotheses(schema)]
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="固定两项与按需补测的对照")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    result = run()
    for name, study in result.items():
        print(name, "补测", dict(study["changes"]), "新维度", dict(study["reopen_changes"]))
        for mode, score in study["scores"].items():
            print(mode, f"{score['correct']}/{score['n']}", "原始字段", score["fields"],
                  "提问", score["questions"])
    if args.json:
        args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2) + chr(10),
                             encoding="utf-8")
