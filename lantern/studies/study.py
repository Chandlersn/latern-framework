"""Reproduce projection discovery with held-out years. Uses only local data."""

import argparse
import csv
import json
from dataclasses import asdict
from datetime import date, timedelta
from itertools import product
from pathlib import Path

from lantern.studies.paths import DATA_DIR
from lantern.discovery import Model, Projection, Record, discover, distinguish
from lantern.theory import Field, Schema


DATA = DATA_DIR / "penguins.csv"
INITIAL = tuple(Projection("value", k) for k in ("指定方", "面馆", "联盟", "载体"))
TICKET_SCHEMA = Schema("判断模拟集市是否收票", "lantern/studies/study.py · tickets，截止日当天有效", {
    **{p.left: Field("category", "given", "面票") for p in INITIAL},
    "票号": Field("category", "id", "面票"), "门店": Field("category", "context", "面票"),
    "出票日": Field("date", "issued", "面票"), "到店日": Field("date", "event", "面票"),
    "截止日": Field("date", "inclusive_end", "面票"),
}, {"deadline": "面票约定了最后兑付日。检验抵达时是否已越过这一上界。"})
MEASURES = {"喙长": "bill_length_mm", "喙深": "bill_depth_mm",
            "鳍长": "flipper_length_mm", "体重": "body_mass_g"}
METRIC_SCHEMA = Schema("区分企鹅种类", "https://allisonhorst.github.io/palmerpenguins/reference/penguins.html", {
    "喙长": Field("mm", "longitudinal", "喙"), "喙深": Field("mm", "transverse", "喙"),
    "鳍长": Field("mm", "longitudinal", "鳍"), "体重": Field("g", "size", "个体"),
}, {"observed": "先以记录的形态尺寸和体重作为物种区分基线。",
    "shape": "检验同一鸟喙的相对细长度能否在绝对尺寸重叠时区分物种。"})


def tickets(year):
    """The three years have disjoint dates and different store associations."""
    rows = []
    for i, (issuer, shop, guild, medium, late) in enumerate(product(
        ("面馆", "联盟"), ("通", "停"), ("通", "停"), ("纸票", "电子票"), (-2, 0, 1, 3)
    )):
        end = date(year, 2, 1) + timedelta(days=(i * 17) % 210)
        visit = end + timedelta(days=late)
        # Designed confounder. It agrees on train, reverses on validation,
        # and varies independently of expiration on test.
        north = {2022: late <= 0, 2023: late > 0, 2024: i % 2 == 0}[year]
        row_id = f"T{year}-{i:03d}"
        raw = {"指定方": issuer, "面馆": shop, "联盟": guild, "载体": medium,
               "票号": row_id, "门店": "北街" if north else "南街",
               "出票日": end - timedelta(days=12 + i % 7), "到店日": visit, "截止日": end}
        label = "收" if raw[issuer] == "通" and visit <= end else "不收"
        rows.append(Record(row_id, raw, label))
    return rows


def penguins(year):
    rows = []
    with DATA.open(encoding="utf-8", newline="") as f:
        for i, row in enumerate(csv.DictReader(f), start=2):
            if int(row["year"]) != year or any(row[k] == "NA" for k in MEASURES.values()):
                continue
            data = {name: float(row[k]) for name, k in MEASURES.items()}
            rows.append(Record(f"csv-{i}", data, row["species"]))
    return rows


def summary(score):
    return {**asdict(score), "accuracy": round(score.accuracy, 6)}


def describe(discovery):
    out = []
    for trial in discovery.rounds:
        out.append({
            "cross_label_pairs": trial.pairs,
            "before": summary(trial.before),
            "proposed": [
                {"axis": c.rule.question, "basis": asdict(c.basis), "train_pairs_split": c.pairs_split,
                 "train_errors_removed": c.errors_removed}
                for c in trial.candidates
            ],
            "validation": [
                {"new": [a.question for a in t.added], "correct": t.score.correct}
                for t in trial.trials
            ],
            "accepted": [p.question for p in trial.accepted],
        })
    return out


def entry(model, train, validation, test, discovery=None):
    result = {
        "budget": model.budget,
        "max_fields": model.max_fields,
        "axes": [p.question for p in model.projections],
        "rules": [asdict(p) for p in model.projections],
        "basis": {p.question: asdict(h) for p, h in model.grounding.items()},
        "train": summary(model.score(train)),
        "validation": summary(model.score(validation)),
    }
    if discovery:
        result["history"] = describe(discovery)
    if test is not None:
        result["test"] = summary(model.score(test))
    return result


def ticket_study(final):
    train, valid = tickets(2022), tickets(2023)
    original = Model(train, INITIAL, 3)
    found = discover(train, valid, TICKET_SCHEMA, INITIAL)
    # A deliberately spurious negative control, kept OUT of the generator.
    store_rule = Projection("is", "门店", threshold="北街")
    store = Model(train, INITIAL + (store_rule,), 3)
    probe = distinguish(found.model, store, train, ["门店"])
    # Negative control. Remove the only genuine extra evidence before fitting.
    blind_schema = TICKET_SCHEMA.without("截止日")
    blind = discover(train, valid, blind_schema, INITIAL)
    test = tickets(2024) if final else None
    results = {
        "原有四轴": entry(original, train, valid, test),
        "门店负对照（人工固定）": entry(store, train, valid, test),
        "隐藏截止日": entry(blind.model, train, valid, test, blind),
        "自动发现": entry(found.model, train, valid, test, found),
    }
    return results, asdict(probe) if probe else None


def penguin_study(final):
    train, valid = penguins(2007), penguins(2008)
    base = Model(train, (), 3)
    single = discover(train, valid, METRIC_SCHEMA, relations=False)
    combined = discover(train, valid, METRIC_SCHEMA)
    single_two = discover(train, valid, METRIC_SCHEMA, relations=False, max_fields=2)
    combined_two = discover(train, valid, METRIC_SCHEMA, max_fields=2)
    test = penguins(2009) if final else None
    return {
        "只按训练频数": entry(base, train, valid, test),
        "只用单项阈值": entry(single.model, train, valid, test, single),
        "允许组合关系": entry(combined.model, train, valid, test, combined),
        "限两项测量·单项阈值": entry(single_two.model, train, valid, test, single_two),
        "限两项测量·允许组合": entry(combined_two.model, train, valid, test, combined_two),
    }


def run(final):
    ticket_results, probe = ticket_study(final)
    return {
        "settings": {"budget": 3, "max_new": 3, "min_validation_gain": .02,
                     "ticket_years": [2022, 2023, 2024], "penguin_years": [2007, 2008, 2009]},
        "probe": probe,
        "tickets": ticket_results,
        "penguins": penguin_study(final),
    }


def main():
    parser = argparse.ArgumentParser(description="投影发现与跨年检验")
    parser.add_argument("--development", action="store_true", help="仅用训练年和验证年")
    parser.add_argument("--json", type=Path, help="写入可复查的逐轮记录")
    args = parser.parse_args()
    report = run(not args.development)
    for key in ("tickets", "penguins"):
        print(key)
        for name, result in report[key].items():
            scores = [f"{part} {result[part]['correct']}/{result[part]['total']}"
                      for part in ("train", "validation", "test") if part in result]
            print(name, "   ".join(scores))
            print("  ", "  ".join(result["axes"]) or "无")
    print("可区分两个假设的单字段改动", report["probe"])
    if args.json:
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + chr(10),
                             encoding="utf-8")


if __name__ == "__main__":
    main()
