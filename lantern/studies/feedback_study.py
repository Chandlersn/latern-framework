"""Grouped, blind comparison of fixed questions and response-driven questions."""

from argparse import ArgumentParser
from collections import Counter
import csv
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
from statistics import median

from lantern.studies.paths import DATA_DIR, PROTOCOLS
from lantern.discovery import Record
from lantern.framework import (AgnesClient, AgnesError, Axis, Contrast, Field, Lantern,
                        Limits, Observation, Task, TextReader)
from lantern.theory import Schema


PROTOCOL = "761ef20a47962b9dbb6ddf518aac80c453a5691210536352dde8b1e127f4661e"


@dataclass(frozen=True)
class Table:
    file: str
    goal: str
    source: str
    columns: str  # '-' marks an ID, '*' marks the hidden target.


TABLES = (
    Table("wine.data", "cultivar", "https://doi.org/10.24432/C5PC7J",
          "* alcohol malic_acid ash alcalinity_of_ash magnesium total_phenols flavanoids "
          "nonflavanoid_phenols proanthocyanins color_intensity hue od280_od315 proline"),
    Table("glass.data", "glass_type", "https://doi.org/10.24432/C5WW2P",
          "- RI Na Mg Al Si K Ca Ba Fe *"),
    Table("zoo.data", "animal_type", "https://doi.org/10.24432/C5R59V",
          "- hair feathers eggs milk airborne aquatic predator toothed backbone breathes "
          "venomous fins legs tail domestic catsize *"),
)


def load(table):
    columns = table.columns.split()
    fields = {k: Field("原表数值", "observed_number", "sample") for k in columns if k not in ("-", "*")}
    schema = Schema(table.goal, table.source, fields, {"observed": "原表登记为输入的测量或编码"})
    rows = []
    with (DATA_DIR / table.file).open(encoding="ascii", newline="") as stream:
        for index, values in enumerate(csv.reader(stream), 1):
            if not values:
                continue
            raw = dict(zip(columns, values, strict=True))
            rows.append(Record(str(index), {k: float(raw[k]) for k in fields}, raw["*"]))
    return schema, tuple(rows)


def fold(fields):
    vector = json.dumps(list(fields.values()), separators=(",", ":"), allow_nan=False)
    return int.from_bytes(sha256(vector.encode()).digest()[:8], "big") % 5


def domain(schema):
    # These tables document observations. They provide no deterministic rule
    # deriving the target from a measurement. Do not invent one for the solver.
    axes = [Axis(k, f"{k} 在当前对象上的原始记录值是多少？") for k in schema.fields]
    target = Field("category", schema.goal, "sample")
    return Lantern.from_types(axes, schema.fields, (), {schema.goal: target}, version="feedback-v1")


def blind(app, reference, subject, values, budget, adaptive, missing=False, *, challenge_scope=None):
    """Only this reader holds test inputs. A review can read at most one extra field."""
    requested = []
    allowed = budget

    def read(_, axis):
        if axis.key in requested or len(requested) >= allowed:
            raise AssertionError("重复或超预算读取")
        requested.append(axis.key)
        if missing and len(requested) == 1:
            return Observation("unknown")
        return Observation("known", values[axis.key], "held-out")

    session = app.session(reader=read)
    result = session.ask(Task(subject, (reference.schema.goal,)), limits=Limits(read_budget=0))
    if result.stop != "no_candidate" or requested:
        raise AssertionError("确定性核查改变，需重新审视实验约定")
    report = session.investigate(reference, limits=Limits(rounds=max(1, budget), read_budget=budget),
                                 adaptive=adaptive)
    if report.spent != len(requested) or result.result.answers:
        raise AssertionError("读取计费错误或将参考判断写回正式答案")
    if challenge_scope is None:
        return report
    allowed = len(requested) + 1
    check = session.challenge(limits=Limits(read_budget=1), scope=challenge_scope)
    if report.spent + check.spent != len(requested) or result.result.answers:
        raise AssertionError("复查计费错误或影响正式答案")
    return report, check


def predict(table):
    schema, records = load(table)
    app = domain(schema)
    partitions = tuple(fold(r.fields) for r in records)
    cases = {}
    for part in range(5):
        train = [r for r, group in zip(records, partitions) if group != part]
        reference = Contrast(schema, train, support=4)
        for r, group in zip(records, partitions):
            if group != part:
                continue
            for budget, missing in ((0, False), (1, False), (2, False), (3, False), (3, True)):
                cases[r.uid, budget, missing] = tuple(
                    blind(app, reference, r.uid, r.fields, budget, policy, missing)
                    for policy in (False, True))
    return cases, {r.uid: r.label for r in records}


def _count(reports, labels):
    return dict(correct=sum(r.majority == label for r, label in zip(reports, labels)),
                reads=sum(r.spent for r in reports),
                unanimous=sum(len(r.votes) == 1 for r in reports),
                errors=sum(len(r.votes) == 1 and r.majority != label for r, label in zip(reports, labels)),
                stops=dict(sorted(Counter(r.status for r in reports).items())))


def score(cases, truth):
    rows = []
    for budget, missing in sorted({(b, m) for _, b, m in cases}):
        pairs = [cases[uid, budget, missing] for uid in truth]
        fixed, adaptive = zip(*pairs)
        labels = tuple(truth.values())
        if any(a.steps and b.steps and a.steps[0].projection != b.steps[0].projection
               for a, b in pairs):
            raise AssertionError("首问不一致")
        changed = sum(tuple(s.projection for s in a.steps[1:]) !=
                      tuple(s.projection for s in b.steps[1:]) for a, b in pairs)
        fixed_only = sum(a.majority == y != b.majority for (a, b), y in zip(pairs, labels))
        adaptive_only = sum(b.majority == y != a.majority for (a, b), y in zip(pairs, labels))
        rows.append(dict(budget=budget, missing=missing, n=len(labels), changed=changed,
                         fixed=_count(fixed, labels), adaptive=_count(adaptive, labels),
                         fixed_only=fixed_only, adaptive_only=adaptive_only))
    return rows


def paired_trial(client=None, *, progress=False, challenge=False):
    """Two unlabelled, constructed inputs. Vary only the automatically chosen first field."""
    schema, rows = load(TABLES[0])
    app = domain(schema)
    reference = Contrast(schema, rows)
    limits = Limits(rounds=3, read_budget=3)
    values = {k: [r.fields[k] for r in rows] for k in schema.fields}
    center = {k: median(column) for k, column in values.items()}
    preview = app.session()
    preview.ask(Task("preview", (schema.goal,)))
    first, = preview.investigate(reference, limits=limits).steps[0].requested
    trials, tokens = {}, []
    for condition, extreme in (("low", min), ("high", max)):
        readings = {**center, first: extreme(values[first])}
        task = Task("合成样本 " + condition, (schema.goal,))

        def read(t, axis):
            k = axis.key
            value = readings[k]
            if client is None:
                return Observation("known", value, "sample")
            raw = str(value)
            docs = {"sample": f"{t.subject}，{k} 的原始记录值为 {raw}。"}
            if progress:
                print("request", len(tokens)+1, condition, k, flush=True)
            item = Axis(k, axis.question + "仅摘录阿拉伯数字，保留小数点和末尾零，不带空格或单位。")
            obs = TextReader(t, docs, client)(t, item)
            tokens.append(client.last_total_tokens)
            if obs.status != "known" or obs.value != raw:
                raise ValueError("模型返回的读数与合成记录不符")
            return Observation("known", float(obs.value), obs.source, obs.quote)

        session = app.session(reader=read)
        baseline = session.ask(task, limits=Limits(read_budget=0))
        report = session.investigate(reference, limits=limits)
        trials[condition] = dict(steps=[(s.question, s.response) for s in report.steps],
                                 status=report.status, spent=report.spent, formal=baseline.stop)
        if challenge:
            check = session.challenge(limits=Limits(read_budget=1))
            trials[condition]["review"] = dict(status=check.status, pivot=check.pivot,
                                               spent=check.spent, votes=dict(check.votes),
                                               question=check.step.question if check.step else None,
                                               response=check.step.response if check.step else None)
    return dict(first=first, trials=trials, requests=len(tokens), tokens=tokens)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--trace", action="store_true", help="逐条输出反馈、预测分布和读取轨迹")
    parser.add_argument("--paired", action="store_true", help="离线对照，只改变自动选中的首项")
    parser.add_argument("--live", action="store_true", help="通过 Agnes 摘录两组合成数据，最多 6 次请求")
    args = parser.parse_args()
    protocol = (PROTOCOLS / "FEEDBACK_PROTOCOL.md").read_text(encoding="utf8")
    if sha256(protocol.encode()).hexdigest() != PROTOCOL:
        raise SystemExit("计分约定已变更，请为新实验另行记录版本。")
    if args.paired or args.live:
        try:
            client = AgnesClient() if args.live else None
            if client:
                print(datetime.now().astimezone().isoformat(timespec="seconds"), client.model, flush=True)
            print(json.dumps(paired_trial(client, progress=args.live), ensure_ascii=False))
        except AgnesError as exc:
            raise SystemExit(str(exc)) from None
        except (TypeError, ValueError):
            raise SystemExit("合成记录未通过校验，已停止。") from None
        return
    for table in TABLES:
        cases, truth = predict(table)
        print(json.dumps({table.file: score(cases, truth)}, ensure_ascii=False), flush=True)
        if args.trace:
            for (uid, budget, missing), pair in cases.items():
                print(json.dumps(dict(table=table.file, row=uid, budget=budget, missing=missing,
                                      fixed=pair[0].to_dict(), adaptive=pair[1].to_dict(),
                                      truth=truth[uid]), ensure_ascii=False))


if __name__ == "__main__":
    main()
