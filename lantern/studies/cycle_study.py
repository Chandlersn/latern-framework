"""Audit the first and last frontiers without using test records in the loop."""

from collections import Counter
from dataclasses import asdict
import json

from lantern.studies.paths import RESULTS
from lantern.studies.lever import LEVER, lever_split
from lantern.discrete.refinement import refine
from lantern.studies.reserve import FLOWER_SCHEMA, SEED_SCHEMA, flower_records, folds, seed_records
from lantern.discrete.selection import balance
from lantern.studies.study import METRIC_SCHEMA, penguins
from lantern.theory import hypotheses


def _cycle(cycle):
    chosen = cycle.search.choose()
    return {
        "pool": len(cycle.search.candidates),
        "combinations": sum(level.evaluated for level in cycle.search.levels),
        "guide": [p.question for p in cycle.guide.projections],
        "training": asdict(cycle.training),
        "ambiguous_paths": cycle.ambiguous_paths, "training_pairs": cycle.pairs,
        "additions": [
            {"question": a.candidate.rule.question, "origin": a.origin, "rows": a.rows,
             "principle": a.candidate.basis.principle.key, "depth": a.candidate.basis.depth,
             "pairs_split": a.candidate.pairs_split, "errors_removed": a.candidate.errors_removed}
            for a in cycle.additions
        ],
        "frontier": [[l.dimensions, l.validation.correct] for l in cycle.search.frontier],
        "selected": [p.question for p in chosen.model.projections],
        "validation": asdict(chosen.validation),
    }


def _audit(search, test):
    choice = search.choose()
    return {"rules": [asdict(p) for p in choice.model.projections],
            "questions": [p.question for p in choice.model.projections],
            "validation": asdict(choice.validation), "test": asdict(choice.model.score(test))}


def evaluate(train, dev, test, schema, *, lever=False):
    train, dev, test = tuple(train), tuple(dev), tuple(test)
    if not test or len({r.uid for r in train + dev + test}) != len(train) + len(dev) + len(test):
        raise ValueError("每条记录应有独立编号，测试集不能为空")
    limits = {"max_axes": 4, "budget": 4 if lever else 3, "max_fields": 4 if lever else 2}
    result = refine(train, dev, schema, **limits)
    plans = {"first": result.cycles[0].search, "final": result.result}
    if lever:
        plans.update({
            "raw": balance(train, dev, schema, max_depth=0, **limits),
            "first_level_only": refine(train, dev, schema, max_depth=1, **limits).result,
            "three_inputs": refine(train, dev, schema, **{**limits, "max_fields": 3}).result,
            "all_at_once": balance(train, dev, schema, **limits),
        })
    # Freeze every selection before scoring any of them on test.
    return {"limits": limits, "stop": result.stop,
            "pool": [asdict(p) for p in result.result.candidates],
            "cycles": [_cycle(c) for c in result.cycles],
            "audit": {key: _audit(search, test) for key, search in plans.items()}}


def _dataset(name, schema, partitions, *, lever=False):
    splits = [evaluate(*parts, schema, lever=lever) for parts in partitions]
    totals = {}
    for mode in splits[0]["audit"]:
        summary = Counter()
        for split in splits:
            summary.update(split["audit"][mode]["test"])
        totals[mode] = dict(summary)
    return {"name": name, "goal": schema.goal, "source": schema.evidence,
            "design": [asdict(h) for h in hypotheses(schema)], "splits": splits, "totals": totals}


def run():
    return [
        _dataset("天平", LEVER, [lever_split()], lever=True),
        _dataset("企鹅", METRIC_SCHEMA, [(penguins(2007), penguins(2008), penguins(2009))]),
        _dataset("鸢尾花", FLOWER_SCHEMA, folds(flower_records())),
        _dataset("小麦", SEED_SCHEMA, folds(seed_records())),
    ]


def write(report):
    (RESULTS / "cycle_results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
    for row in report:
        print(row["name"], [s["stop"] for s in row["splits"]])
        for mode, score in row["totals"].items():
            print(" ", mode, f"{score['correct']}/{score['total']}",
                  "提问", score["questions"], "读取", score["fields"])


if __name__ == "__main__":
    from lantern.studies.publishing.cycle_report import write_page
    result = run()
    write(result)
    write_page(result)
