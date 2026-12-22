"""Test the incremental contribution of repeated contrasts on the same recorded values."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
from datetime import datetime
from fractions import Fraction
from hashlib import sha256
from itertools import count, product
import json
from math import fsum

from lantern.studies.paths import PROTOCOLS
from lantern.studies.budget_study import _schema
from lantern.discovery import Record
from lantern.studies.feedback_study import domain
from lantern.framework import AgnesClient, AgnesError, Contrast, ReviewPolicy
from lantern.framework.evaluation.interaction import partition
from lantern.framework.evaluation.relations import contrast
from lantern.studies.interaction_study import read_trials, run


PROTOCOL = "2885dd503224a487a70480c2d3e92dfd964fe3a3e2c3d16564a624d7be923947"
DATASETS = ("htru2", "rice", "magic", "digits", "banknote", "robot", "satellite")


def cube(*, reverse=False):
    """Binary parity hidden inside a single path. Lower-order marginal risks are all 1/2."""
    schema = _schema("abc", "group", "构造记录")
    ref = [Record(f"ref{a}{b}{i}", dict(a=a, b=b, c=int(i >= (6 if a == b == 0 else 2))),
                  "ABCD"[2*a+b]) for a, b, i in product(range(2), range(2), range(8))]
    ids = count()
    rows = []
    for part in (0, 1):
        for indices in product(range(4), repeat=3):
            while partition(uid := f"cube{next(ids)}") != part:
                pass
            fields = {k: (10 + 3*(i % 2) + 20*(i >= 2) + (1-part))/100
                      for k, i in zip("abc", indices)}
            error = sum(i >= 2 for i in indices) % 2 ^ int(reverse and part == 1)
            rows.append(Record(uid, fields, "B" if error else "A"))
    return domain(schema), Contrast(schema, ref), rows


def paired_trial(client=None):
    app, ref, rows = cube()
    policy = ReviewPolicy.fit(app, ref, rows, scope="auto", reproject=True, max_order=4)
    return read_trials(app, ref, policy, (dict(a=.115, b=.115, c=.115),
                                          dict(a=.115, b=.115, c=.315)), client)


def score(cases, held, phase):
    """Only this pass sees held-out labels. Repeated objects on a path share one search."""
    stats, choices, levels = Counter(), Counter(), defaultdict(Counter)
    paths, assessed, activated = set(), set(), {}
    audit = []
    losses = defaultdict(list)
    for (vote, _, _, keys, before, after), row in zip(cases, held, strict=True):
        item = before if phase == "before" else after
        if item is None or item.phase is None:
            continue
        path = keys[0 if phase == "before" else 1]
        paths.add(path)
        error = int(vote != row.label)
        stats["total"] += 1
        stats["errors"] += error
        if item.selected is None:
            stats[item.status] += 1
            continue
        for check in item.levels:
            counts = levels[check.order, check.status]
            counts["objects"] += 1
            if path not in assessed:
                counts["paths"] += 1
                counts["candidates"] += check.candidates
                if check.status in ("fragile_gain", "fragile_direction"):
                    audit.append(dict(check=check.to_dict(), losses={key: tab.validation_loss
                                                                    for key, tab in item.tables.items()},
                                      baseline=item.base))
        if not item.levels:
            stats["no_higher_check"] += 1
        assessed.add(path)
        stats["assessed"] += 1
        stats["assessed_errors"] += error
        choices[item.selected] += 1
        baseline = item.scores[item.base or item.selected]
        losses["baseline"].append((baseline-error)**2)
        losses["selected"].append((item.risk-error)**2)
        if item.status == "recursive":
            stats["activated"] += 1
            stats["activated_errors"] += error
            table = item.tables[item.selected]
            size = len(table.fit_counts)
            if path not in activated:
                activated[path] = dict(table=table.to_dict(), counts=[0]*size,
                                       errors=[0]*size, base=item.base,
                                       levels=[c.to_dict() for c in item.levels],
                                       losses=defaultdict(list))
            detail = activated[path]
            detail["counts"][item.cells[item.selected]] += 1
            detail["errors"][item.cells[item.selected]] += error
            scores = dict(baseline=baseline, selected=item.risk)
            for key in ("matched", "lower"):
                scores[key] = item.scores[f"{key}_{len(table.cuts)}"]
            for key, value in scores.items():
                loss = (value-error)**2
                losses["active_"+key].append(loss)
                detail["losses"][key].append(loss)
    for detail in activated.values():
        detail["metrics"] = {k: round(fsum(v)/len(v), 9) for k, v in detail.pop("losses").items()}
        detail["test_delta"] = (float(contrast(tuple(map(Fraction, detail["errors"], detail["counts"]))))
                                if min(detail["counts"]) else None)
    metrics = {key: round(fsum(values)/len(values), 9) for key, values in losses.items()}
    tiers = [dict(order=k, status=s, **counts) for (k, s), counts in sorted(levels.items())]
    for key in ("assessed", "assessed_errors", "activated", "activated_errors"):
        stats.setdefault(key, 0)
    return dict(**stats, total_paths=len(paths), assessed_paths=len(assessed),
                activated_paths=len(activated), choices=dict(choices), metrics=metrics,
                levels=tiers, details=list(activated.values()), fragile=audit)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--trace", action="store_true", help="另输出每条记录的预测和计分标签")
    parser.add_argument("--paired", action="store_true", help="用两组三项合成读数演示递归")
    parser.add_argument("--live", action="store_true", help="用 Agnes 摘录合成数值，最多六次请求")
    args = parser.parse_args()
    raw = (PROTOCOLS / "RECURSION_PROTOCOL.md").read_text(encoding="utf8")
    if sha256(raw.encode()).hexdigest() != PROTOCOL:
        raise SystemExit("递归检验约定已变化")
    if args.paired or args.live:
        try:
            client = AgnesClient() if args.live else None
            if client:
                print(datetime.now().astimezone().isoformat(timespec="seconds"), client.model, flush=True)
            print(json.dumps(paired_trial(client), ensure_ascii=False))
        except AgnesError as exc:
            raise SystemExit(str(exc)) from None
        except (TypeError, ValueError):
            raise SystemExit("合成记录未通过校验，已停止。") from None
        return
    runs = [(name, run(name, max_order=4)) for name in DATASETS]
    for name, (meta, cases, held) in runs:
        phases = {p: score(cases, held, p) for p in ("before", "after")}
        print(json.dumps({name: dict(**meta, **phases)}, ensure_ascii=False))
        if args.trace:
            for (vote, _, _, _, before, after), row in zip(cases, held, strict=True):
                print(json.dumps(dict(dataset=name, uid=row.uid, vote=vote, truth=row.label,
                                      before=before.to_dict(), after=after.to_dict() if after else None),
                                 ensure_ascii=False))


if __name__ == "__main__":
    main()
