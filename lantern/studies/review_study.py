"""Blind review of unanimous votes. Run both policies before revealing any test scores."""

from argparse import ArgumentParser
from collections import Counter
import csv
from datetime import datetime
from hashlib import sha256
import json

from lantern.studies.paths import DATA_DIR, PROTOCOLS
from lantern.discovery import Record
from lantern.studies.feedback_study import PROTOCOL, TABLES, Table, blind, domain, fold, load, paired_trial
from lantern.framework import AgnesClient, AgnesError, Contrast, Field, Schema


REVIEW_PROTOCOL = "232c86b9512484f6620331732f27b68502bdc187c85bce8d3bb8e4c96096f866"
SPAN_PROTOCOL = "1cdf5f3637f1c8ee66d1769fe5a0fe337d675bb650f5af99e1737610dc13f2d3"
RADAR = Table("ionosphere.data", "signal_class", "https://doi.org/10.24432/C5W01B",
              " ".join([f"input_{i}" for i in range(1, 35)] + ["*"]))
FILES = {
    "segmentation.data": "ed5b5aee8081bbe875357149f73f50d7085e22cc0897f5b52eb7b52fea969a5b",
    "segmentation.test": "2e9e966479d54c6aaec309059376dd9c89c1b46bf3a23aceeefb36d20d93a189",
}


def _regions(filename):
    data = (DATA_DIR / filename).read_bytes()
    if sha256(data).hexdigest() != FILES[filename]:
        raise ValueError("图块原始文件校验不符")
    lines = csv.reader(t for t in data.decode("ascii").splitlines() if t.strip() and not t.startswith(";"))
    keys = tuple(next(lines))
    if len(set(keys)) != 19 or len(keys) != 19:
        raise ValueError("图块字段不完整")
    rows = tuple(Record(f"{filename}/{i}", dict(zip(keys, map(float, values), strict=True)), label)
                 for i, (label, *values) in enumerate(lines, 1))
    return keys, rows


def regions():
    keys, train = _regions("segmentation.data")
    other, test = _regions("segmentation.test")
    if keys != other or (len(train), len(test)) != (210, 2100):
        raise ValueError("图块参考与测试文件不匹配")
    schema = Schema("region_class", "https://doi.org/10.24432/C5GP4N",
                    {k: Field("原表数值", "observed_number", "sample") for k in keys},
                    {"observed": "原表登记为输入的测量或编码"})
    vectors = {tuple(r.fields.values()) for r in train}
    held = tuple(r for r in test if tuple(r.fields.values()) not in vectors)
    return schema, train, held, len(test)-len(held)


def compare(app, reference, subject, values):
    initial, local = blind(app, reference, subject, values, 3, True, challenge_scope="without_one")
    if initial.status != "reference_agreement":
        if local.status != "not_applicable" or local.spent:
            raise AssertionError("未经一致投票就执行了复查")
        return initial, None, None
    # Separate sessions prevent the first check's observations from affecting the second.
    replay, full = blind(app, reference, subject, values, 3, True, challenge_scope="all")
    if initial != replay or local.without != full.without:
        raise AssertionError("两组复查的起点不同")
    return initial, local, full


def predict(schema, splits):
    app = domain(schema)
    cases, truth = {}, {}
    for train, held in splits:
        reference = Contrast(schema, train, support=4)
        for r in held:
            if r.uid in cases:
                raise AssertionError("重复计分")
            cases[r.uid] = compare(app, reference, r.uid, r.fields)
            truth[r.uid] = r.label
    return cases, truth


def retrospective(table):
    schema, rows = load(table)
    parts = tuple(fold(r.fields) for r in rows)
    splits = (([r for r, p in zip(rows, parts) if p != i], [r for r, p in zip(rows, parts) if p == i])
              for i in range(5))
    return predict(schema, splits)


def _flags(signals, errors):
    flagged = {k for k, v in signals.items() if v is True}
    kept = {k for k, v in signals.items() if v is False}
    return dict(assessed=len(flagged)+len(kept), flagged_errors=len(flagged & errors),
                flagged_correct=len(flagged - errors), missed_errors=len(errors - flagged),
                kept=len(kept), kept_errors=len(kept & errors),
                unassessed_errors=len(errors - flagged - kept))


def _either(a, b):
    if a or b:
        return True
    return None if a is None or b is None else False


def score(cases, truth, *, span=False):
    if cases.keys() != truth.keys():
        raise ValueError("测试对象与标签不匹配")
    agreed = {k for k, (r, _, _) in cases.items() if r.status == "reference_agreement"}
    errors = {k for k in agreed if cases[k][0].majority != truth[k]}
    result = dict(n=len(cases), correct=sum(r.majority == truth[k] for k, (r, _, _) in cases.items()),
                  reads=sum(r.spent for r, _, _ in cases.values()), agreed=len(agreed), errors=len(errors))
    any_rival, at_least_half = {}, {}
    for k in agreed:
        check = cases[k][1]
        if check.pivot is None:
            any_rival[k] = at_least_half[k] = False if check.status == "no_rivals" else None
            continue
        counts = check.without[check.pivot].votes
        any_rival[k] = len(counts) > 1
        at_least_half[k] = 2*counts[check.original] <= sum(counts.values())
    result.update(any_rival=_flags(any_rival, errors), at_least_half=_flags(at_least_half, errors))
    flags = {}
    for i, scope in enumerate(("without_one", "all"), 1):
        checks = {k: cases[k][i] for k in agreed}
        signals = {k: c.warning for k, c in checks.items()}
        flags[scope] = {k for k, v in signals.items() if v}
        result[scope] = dict(**_flags(signals, errors), extra_reads=sum(c.spent for c in checks.values()),
                             statuses=dict(sorted(Counter(c.status for c in checks.values()).items())))
    for scope, other in (("without_one", "all"), ("all", "without_one")):
        only = flags[scope] - flags[other]
        result[scope].update(only_errors=len(only & errors), only_correct=len(only - errors))
    if span:
        outside = {k: cases[k][1].outside_span for k in agreed}
        either = {k: _either(outside[k], cases[k][1].warning) for k in agreed}
        result.update(outside_span=_flags(outside, errors), either=_flags(either, errors),
                      stops=dict(sorted(Counter(r.status for r, _, _ in cases.values()).items())))
    return result


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--trace", action="store_true", help="另输出逐条判断与票数")
    parser.add_argument("--span", action="store_true", help="另检验已读数值的范围，加入独立的雷达数据")
    parser.add_argument("--paired", action="store_true", help="离线检验两组合成读数")
    parser.add_argument("--live", action="store_true", help="用 Agnes 摘录合成读数，最多 8 次请求")
    args = parser.parse_args()
    protocols = {"FEEDBACK_PROTOCOL.md": PROTOCOL, "REVIEW_PROTOCOL.md": REVIEW_PROTOCOL}
    if args.span:
        protocols["SPAN_PROTOCOL.md"] = SPAN_PROTOCOL
    for filename, expected in protocols.items():
        if sha256((PROTOCOLS / filename).read_text(encoding="utf8").encode()).hexdigest() != expected:
            raise SystemExit(f"{filename} 与计分约定不一致")
    if args.paired or args.live:
        try:
            client = AgnesClient() if args.live else None
            if client:
                print(datetime.now().astimezone().isoformat(timespec="seconds"), client.model, flush=True)
            result = paired_trial(client, progress=args.live, challenge=True)
            print(json.dumps(result, ensure_ascii=False))
        except AgnesError as exc:
            raise SystemExit(str(exc)) from None
        except (TypeError, ValueError):
            raise SystemExit("合成记录未通过校验，已停止。") from None
        return
    schema, train, held, removed = regions()
    runs = [("segmentation.test", removed, *predict(schema, [(train, held)]))]
    runs.extend((t.file, 0, *retrospective(t)) for t in TABLES)
    if args.span:
        raw = (DATA_DIR / RADAR.file).read_bytes()
        if sha256(raw).hexdigest() != "46d52186b84e20be52918adb93e8fb9926b34795ff7504c24350ae0616a04bbd":
            raise SystemExit("雷达数据原文件校验不符")
        runs.append((RADAR.file, 0, *retrospective(RADAR)))
    for name, excluded, cases, truth in runs:
        summary = dict(excluded=excluded, **score(cases, truth, span=args.span))
        print(json.dumps({name: summary}, ensure_ascii=False))
        if args.trace:
            for k, (r, local, full) in cases.items():
                print(json.dumps(dict(table=name, row=k, initial=r.to_dict(), truth=truth[k],
                                      without_one=local.to_dict() if local else None,
                                      all=full.to_dict() if full else None), ensure_ascii=False))


if __name__ == "__main__":
    main()
