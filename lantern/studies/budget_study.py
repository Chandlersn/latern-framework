"""Freeze a batch of extra questions before revealing their answers or test labels."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
import json

from lantern.studies.paths import DATA_DIR, PROTOCOLS
from lantern.discovery import Record
from lantern.studies.feedback_study import domain
from lantern.framework import (AgnesClient, AgnesError, Axis, Contrast, Field, Limits, Observation,
                        ReviewPolicy, Schema, Task, TextReader)


PROTOCOL = "a1befa0ed96836bad96e5a869b46b203ca20cfae310ba1910246d4934b9edd16"
MAJORITY_PROTOCOL = "209cbb7992d8be8adef8df4bd9d25c54f7a4708b1207e8026092cfb78b3a5e73"
FILES = {
    "Dry_Bean_Dataset.arff": "b2a4a76a2aedfb8ed415adfc1bfc70b5f202cb00cb72e500766e364c14834014",
    "winequality-white.csv": "76c3f809815c17c07212622f776311faeb31e87610d52c26d87d6e361b169836",
    "HTRU_2.csv": "b13b4d8929e96ecd196e464c1c8a454c3ac2ffa631015f6388957531a9923f59",
    "Rice_Cammeo_Osmancik.arff": "1af97883100c89de2ea2972f7a28d428f4f1c14711a61defc0b0569e9eb65665",
    "magic04.data": "e9314b7ebd4b4b59a3b3d65f7316663963777b16a46786877651dbbaa640b36a",
    "pendigits.tra": "e2b9eb9f0d0467e2b64a4816a3420edf2b8043447576f4b84337aba44a9f97d3",
    "pendigits.tes": "8bd03229c5c5291fefe43e45465dd948d2645bf23328b9d993e0b777666b2015",
    "data_banknote_authentication.txt": "d0539aaed2139ba7a587b3e34fb345ce503ff7d5d33dbf9912d8e195ce425cb9",
    "sensor_readings_24.data": "6e9728dedef8b35e31ba0be11aea85aa53bd248ab33652777df81b95a4cc8c00",
    "sat.trn": "e896dc88a960fa2404160fc4c3cb3dc53fcf4afd80ba920bf2d261bd42d12613",
    "sat.tst": "4b9167b8a92baafafed7c8809aef86d0683a5e685c19d98d119fa6974f0f2479",
}
LEVELS = (0, 10, 25, 50, 100)
INITIAL = Limits(rounds=3, read_budget=3)
REVIEW = Limits(read_budget=1)


def _schema(cols, goal, source):
    return Schema(goal, source, {k: Field("原表数值", "observed_number", "sample") for k in cols},
                  {"observed": "原表登记为输入的测量或编码"})


def _unique(filename, schema):
    data = (DATA_DIR / filename).read_bytes()
    if sha256(data).hexdigest() != FILES[filename]:
        raise ValueError("原始文件校验失败")
    lines = data.decode("utf-8-sig").splitlines()
    if filename.endswith(".arff"):
        marker = next(i for i, line in enumerate(lines) if line.strip().upper() == "@DATA")
        lines = lines[marker+1:]
    elif filename == "winequality-white.csv":
        lines = lines[1:]
    parsed = []
    rows = {}
    for i, line in enumerate(lines, 1):
        if not line.strip() or line.lstrip().startswith("%"):
            continue
        if filename == "winequality-white.csv":
            raw, label = line.split(";")[:-1], line.split(";")[-1]
        else:
            *raw, label = line.replace(",", " ").split()
        values = tuple(map(float, raw))
        parsed.append(values)
        if values not in rows:
            fields = dict(zip(schema.fields, values, strict=True))
            rows[values] = Record(f"{filename}/{i}", fields, label)
    return rows, len(parsed)-len(rows)


def _split_key(vector):
    data = json.dumps(vector, separators=(",", ":"), allow_nan=False)
    return sha256(data.encode()).digest()


def _tie(row):
    return sha256(("lantern-budget-v1/" + row.uid.split("/")[-1]).encode()).digest()


def split(dataset):
    test_file = None
    if dataset == "robot":
        source, target, size, doi = "sensor_readings_24.data", "motion", 24, "C57C8W"
    elif dataset == "satellite":
        source, target, size, doi = "sat.trn", "surface", 36, "C55887"
        test_file = "sat.tst"
    elif dataset == "banknote":
        source, target, size, doi = "data_banknote_authentication.txt", "group", 4, "C55P57"
    elif dataset == "magic":
        source, target, size, doi = "magic04.data", "event_class", 10, "C52C8B"
    elif dataset == "htru2":
        source, target, size, doi = "HTRU_2.csv", "pulse", 8, "C5DK6R"
    elif dataset == "rice":
        source, target, size, doi = "Rice_Cammeo_Osmancik.arff", "variety", 7, "C5MW4Z"
    elif dataset == "bean":
        source, target, size, doi = "Dry_Bean_Dataset.arff", "variety", 16, "C50S4B"
    elif dataset == "wine":
        source, target, size, doi = "winequality-white.csv", "quality", 11, "C56S3T"
    elif dataset == "digits":
        source, target, size, doi = "pendigits.tra", "digit", 16, "C5MG6K"
        test_file = "pendigits.tes"
    else:
        raise ValueError("未知数据表")
    schema = _schema((f"input_{i+1}" for i in range(size)), target, "https://doi.org/10.24432/" + doi)
    rows, duplicates = _unique(source, schema)
    ordered = [rows[v] for v in sorted(rows, key=_split_key)]
    train, remaining = ordered[:256], ordered[256:]
    removed = {source: duplicates}
    if test_file is None:
        half = len(remaining)//2
        calibration, held = remaining[:half], remaining[half:]
    else:
        calibration = remaining
        test, removed[test_file] = _unique(test_file, schema)
        held = [r for v, r in test.items() if v not in rows]
        removed["overlap"] = len(test)-len(held)
    return schema, train, calibration, sorted(held, key=_tie), removed


def _begin(app, reference, uid, read):
    session = app.session(reader=read)
    task = Task(uid, (reference.schema.goal,))
    result = session.ask(task, limits=Limits(read_budget=0))
    if result.stop != "no_candidate" or result.result.answers:
        raise AssertionError("正式核查条件发生变化")
    return session, session.investigate(reference, limits=INITIAL)


def run(dataset, *, scope="without_one"):
    schema, train, calibration, held, removed = split(dataset)
    app, reference = domain(schema), Contrast(schema, train)
    policy = ReviewPolicy.fit(app, reference, calibration, initial=INITIAL, review=REVIEW, scope=scope)
    # The reader cannot return a check value during planning, even by accident.
    sessions, reports, calls = [], [], []
    allowed = set()

    def reader(index, fields):
        def read(_, axis):
            if index < len(reports) and index not in allowed:
                raise AssertionError("未获分配的复查请求")
            if axis.key in calls[index] or len(calls[index]) >= 4:
                raise AssertionError("重复或超预算读取")
            calls[index].append(axis.key)
            return Observation("known", fields[axis.key], "measurement")
        return read

    for i, row in enumerate(held):
        calls.append([])
        session, initial = _begin(app, reference, row.uid, reader(i, row.fields))
        if initial.spent != len(calls[i]) or initial.spent > 3:
            raise AssertionError("原轨迹读取数量不符")
        sessions.append(session)
        reports.append(initial)
    batch = policy.prepare(sessions)
    eligible = {i for i, item in enumerate(batch.offers) if item.cost == 1}
    plans = {(level, strategy): batch.plan(len(eligible)*level//100, objective=strategy)
             for level in LEVELS for strategy in ("detected", "errors")}
    primary = plans[25, "detected"]
    allowed.update(primary.selected)
    result = primary.execute()
    if result.stale or result.spent != len(allowed) or set(result.checks) != allowed:
        raise AssertionError("实际复查偏离冻结计划")
    for i in range(len(held)):
        if len(calls[i]) != reports[i].spent + (i in allowed):
            raise AssertionError("分配对象和读取记录不符")
    # Counterfactual scoring is a separate pass, never used by the planner.
    checks = dict(result.checks)
    remaining = eligible - allowed
    allowed.update(remaining)
    for i in sorted(remaining):
        checks[i] = sessions[i].challenge(limits=REVIEW, scope=scope)
    if any(c.spent != 1 or c.step.question != batch.offers[i].question for i, c in checks.items()):
        raise AssertionError("实际读取与预告问题不符")
    if sum(map(len, calls)) != sum(r.spent for r in reports) + len(checks):
        raise AssertionError("额外计分的读取数量不符")
    meta = dict(removed=removed, reference=len(train), calibration=policy.to_dict(),
                primary_reads=result.spent, scoring_reads=len(remaining))
    return meta, reports, batch, plans, checks, held


def indistinguishable(reports, checks, held):
    """Post-score diagnostic. Keep exact predicates, not rounded question text."""
    binary, positions = defaultdict(Counter), defaultdict(Counter)
    all_used = 0
    for i, check in checks.items():
        if check.warning is not False:
            continue
        steps = (*reports[i].steps, check.step)
        path = tuple((s.projection, s.response) for s in steps)
        key = check.scope, path
        correct = reports[i].majority == held[i].label
        binary[key][correct] += 1
        positions[key, tuple(x.position for x in check.exclusions)][correct] += 1
        if not correct and len({k for s in steps for k in s.projection.inputs}) == len(held[i].fields):
            all_used += 1
    mixed = [v for v in binary.values() if v[False] and v[True]]
    return dict(missed_after_all_fields=all_used, mixed_paths=len(mixed),
                missed_sharing_path=sum(v[False] for v in mixed),
                correct_sharing_path=sum(v[True] for v in mixed),
                missed_sharing_positions=sum(v[False] for v in positions.values() if v[True]))


def score(meta, reports, batch, plans, checks, held):
    errors = {i for i, r in enumerate(reports) if r.majority != held[i].label}
    agreed = {i for i, r in enumerate(reports) if r.status == "reference_agreement"}
    divided = set()
    if meta["calibration"]["scope"] == "auto":
        divided = {i for i, r in enumerate(reports) if r.status in ("round_limit", "read_limit")
                   and 2*max(r.votes.values()) > sum(r.votes.values())}
    eligible = set(checks)
    target = agreed | divided
    if not eligible <= target:
        raise AssertionError("预算复查对象超出约定范围")
    wrong = target & errors
    warnings = {i for i, c in checks.items() if c.warning}
    detected, false = warnings & wrong, warnings - wrong
    unsupported = {i for i, o in enumerate(batch.offers) if o.status == "insufficient_support"}

    def count(indices):
        chosen = set(indices)
        fraction = len(chosen)/len(eligible) if eligible else 0
        return dict(reads=len(chosen), flagged_errors=len(chosen & detected),
                    false_alarms=len(chosen & false), missed=len(wrong - (chosen & detected)),
                    detectable_deferred=len(detected - chosen),
                    uniform_errors=round(len(detected)*fraction, 3),
                    uniform_false=round(len(false)*fraction, 3))

    levels = []
    for level in LEVELS:
        main, risk = (plans[level, k] for k in ("detected", "errors"))
        k = min(len(main.selected), len(risk.selected))
        result = dict(percent=level, budget=main.read_budget, detected=count(main.selected),
                      errors=count(risk.selected))
        if len(main.selected) != len(risk.selected):
            result["common"] = dict(detected=count(main.selected[:k]), errors=count(risk.selected[:k]))
        levels.append(result)
    return dict(**meta, n=len(held), correct=len(held)-len(errors), reads=sum(r.spent for r in reports),
                agreed=len(agreed), agreed_errors=len(agreed & errors),
                divided=len(divided), divided_errors=len(divided & errors),
                target=len(target), errors=len(wrong), eligible=len(eligible),
                no_question_errors=len(wrong - eligible), undetected_errors=len((wrong & eligible) - detected),
                initial_stops=dict(sorted(Counter(r.status for r in reports).items())),
                insufficient=len(unsupported), unsupported_detectable=len(unsupported & detected),
                diagnostic=indistinguishable(reports, checks, held),
                unassessed=sum(c.warning is None for c in checks.values()), full=count(eligible),
                stops=dict(sorted(Counter(o.status for o in batch.offers).items())),
                primary_reasons=dict(sorted(Counter(plans[25, "detected"].reasons).items())),
                levels=levels)


def example():
    """A more error-prone path can also be harder for the new question to challenge."""
    schema = _schema("ab", "group", "两项合成测量")
    inputs = [(0, 0)]*6 + [(0, 1)]*2 + [(1, 0)] + [(1, 1)]*7
    train = [Record(f"train{i}", dict(a=a, b=b), "AB"[a]) for i, (a, b) in enumerate(inputs)]
    calibration = [Record(f"prior{i}", dict(a=i//4, b=b), label)
                   for i, (b, label) in enumerate(zip((.1, .2, .3, .9, .11, .12, .8, .9), "BBBAAABB"))]
    app, ref = domain(schema), Contrast(schema, train)
    return app, ref, calibration


def paired_trial(client=None):
    app, ref, calibration = example()
    policy = ReviewPolicy.fit(app, ref, calibration)
    sessions, calls, tokens = [], [], []

    def reader(i):
        def read(task, axis):
            if len(calls) >= 3:
                raise AssertionError("超过合成样本读取上限")
            value = {"a": i, "b": .23}[axis.key]
            calls.append((task.subject, axis.key))
            if client is None:
                return Observation("known", value, "sample")
            raw = str(value)
            docs = {"sample": f"{task.subject}，{axis.key} 的原始记录值为 {raw}。"}
            item = Axis(axis.key, axis.question + "仅摘录阿拉伯数字，保留小数点和末尾零，不带空格或单位。")
            obs = TextReader(task, docs, client)(task, item)
            tokens.append(client.last_total_tokens)
            if obs.status != "known" or obs.value != raw:
                raise ValueError("合成记录读数不符")
            return Observation("known", float(obs.value), obs.source, obs.quote)
        return read

    for i, subject in enumerate(("合成甲", "合成乙")):
        session, _ = _begin(app, ref, subject, reader(i))
        sessions.append(session)
    batch = policy.prepare(sessions)
    main, risk = batch.plan(1), batch.plan(1, objective="errors")
    result = main.execute()
    return dict(offers=batch.to_dict()["offers"], risk=risk.selected, selected=main.selected,
                calls=calls, spent=result.spent, statuses=[c.status for c in result.checks.values()],
                tokens=tokens)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--trace", action="store_true", help="输出每个对象在分配前的依据与事后结果")
    parser.add_argument("--majority", action="store_true", help="另允许复查限额处的严格多数，加入第三份材料")
    parser.add_argument("--paired", action="store_true", help="离线演示合成材料的两种复查分配")
    parser.add_argument("--live", action="store_true", help="使用 Agnes 摘录合成材料，最多三次请求")
    args = parser.parse_args()
    protocol = (PROTOCOLS / "BUDGET_PROTOCOL.md").read_text(encoding="utf8")
    if sha256(protocol.encode()).hexdigest() != PROTOCOL:
        raise SystemExit("复查预算的检验约定已变化")
    if args.majority:
        other = (PROTOCOLS / "MAJORITY_PROTOCOL.md").read_text(encoding="utf8")
        if sha256(other.encode()).hexdigest() != MAJORITY_PROTOCOL:
            raise SystemExit("多数票的检验约定已变化")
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
    datasets = ("robot", "satellite", "banknote") if args.majority else ("robot", "satellite")
    scope = "auto" if args.majority else "without_one"
    runs = [(dataset, run(dataset, scope=scope)) for dataset in datasets]
    for dataset, results in runs:
        print(json.dumps({dataset: score(*results)}, ensure_ascii=False))
        if args.trace:
            _, reports, batch, plans, checks, held = results
            for i, r in enumerate(reports):
                print(json.dumps(dict(dataset=dataset, uid=held[i].uid, vote=r.majority, stop=r.status,
                                      path=[(s.question, s.response) for s in r.steps],
                                      offer=batch.offers[i].to_dict(),
                                      reasons={f"{p}/{s}": v.reasons[i] for (p, s), v in plans.items()},
                                      check=checks[i].to_dict() if i in checks else None, truth=held[i].label),
                                 ensure_ascii=False))


if __name__ == "__main__":
    main()
