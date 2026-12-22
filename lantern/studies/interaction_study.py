"""Compare fixed path, one new cut, additive effects and their interaction on recorded values."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
from itertools import count
import json

from lantern.studies.paths import PROTOCOLS
from lantern.studies.budget_study import INITIAL, REVIEW, _begin, example, split
from lantern.discovery import Record
from lantern.studies.feedback_study import domain
from lantern.framework import AgnesClient, AgnesError, Axis, Contrast, Observation, ReviewPolicy, TextReader
from lantern.framework.evaluation.interaction import partition


PROTOCOL = "1611e9183a5c6fd1b61119531af2f2a14edccbaeacc3223d7f60434d98f71e9f"


def crossed(*, reverse=False):
    """Two individually balanced measurements. Only their combination reveals the error."""
    ids = count()
    rows = []
    for part in (0, 1):
        for i in range(8):
            for j in range(8):
                while partition(uid := f"cal{next(ids)}") != part:
                    pass
                a = (10 + 2*i + part + 20*(i >= 4))/100
                b = (10 + 2*j + part + 20*(j >= 4))/100
                error = (i >= 4) ^ (j >= 4) ^ (reverse and part == 1)
                rows.append(Record(uid, dict(a=a, b=b), "B" if error else "A"))
    return rows


def paired_trial(client=None):
    app, ref, _ = example()
    policy = ReviewPolicy.fit(app, ref, crossed(), scope="auto", reproject=True)
    return read_trials(app, ref, policy, ({"a": .15, "b": .15}, {"a": .15, "b": .41}), client)


def read_trials(app, ref, policy, samples, client=None):
    calls, tokens, trials = [], [], []
    for subject, sample in zip(("合成甲", "合成乙"), samples, strict=True):
        def read(task, axis):
            if len(calls) >= sum(map(len, samples)) or (task.subject, axis.key) in calls:
                raise AssertionError("超过合成材料读取上限")
            value = sample[axis.key]
            calls.append((task.subject, axis.key))
            if client is None:
                return Observation("known", value, "sample")
            raw = str(value)
            docs = {"sample": f"{task.subject}，{axis.key} 的原始记录值为 {raw}。"}
            item = Axis(axis.key, axis.question + "仅摘录阿拉伯数字，保留小数点和末尾零，不带空格或单位。")
            obs = TextReader(task, docs, client)(task, item)
            tokens.append(client.last_total_tokens)
            if obs.status != "known" or obs.value != raw or obs.source != "sample":
                raise ValueError("合成材料核对失败")
            return Observation("known", float(obs.value), obs.source, obs.quote)

        session, vote = _begin(app, ref, subject, read)
        before = policy.reproject(session)
        check = session.challenge(limits=REVIEW, scope="auto")
        after = policy.reproject(session)
        trials.append(dict(subject=subject, path=[s.response for s in (*vote.steps, check.step)],
                           vote=vote.majority, check=check.status, before=before.scores.get("path"),
                           after=dict(after.scores), selected=after.selected, extra=before.spent+after.spent))
    return dict(trials=trials, calls=calls, tokens=tokens)


def _project(policy, session, reads):
    before = tuple(reads)
    result = policy.reproject(session)
    if tuple(reads) != before or result.spent:
        raise AssertionError("重新投影用了新读数")
    return result


def replay(app, reference, policy, subject, fields):
    reads = []
    allowed = True

    def read(_, axis):
        if not allowed or axis.key in reads:
            raise AssertionError("计划外或重复读取")
        reads.append(axis.key)
        return Observation("known", fields[axis.key], "measurement")

    session, report = _begin(app, reference, subject, read)
    allowed = False
    if report.spent != len(reads) or report.spent > 3:
        raise AssertionError("原预算不符")
    before = _project(policy, session, reads)
    allowed = True
    check = session.challenge(limits=REVIEW, scope="auto")
    allowed = False
    after = _project(policy, session, reads) if check.warning is False else None
    if report.spent+check.spent != len(reads) or check.spent > 1:
        raise AssertionError("复查预算不符")
    first = report.trigger, report.majority, tuple((s.projection, s.response) for s in report.steps)
    second = (first, check.scope, check.step.projection, check.step.response) if after is not None else None
    return report.majority, report.spent, check.spent, (first, second), before, after


def run(dataset, *, max_order=2):
    schema, train, calibration, held, removed = split(dataset)
    app, reference = domain(schema), Contrast(schema, train)
    policy = ReviewPolicy.fit(app, reference, calibration, initial=INITIAL, review=REVIEW,
                              scope="auto", reproject=True, max_order=max_order)
    cases = [replay(app, reference, policy, r.uid, r.fields) for r in held]
    meta = dict(removed=removed, reference=len(train), calibration=len(calibration), n=len(held),
                original_reads=sum(r[1] for r in cases), review_reads=sum(r[2] for r in cases),
                extra_reads=sum(r[4].spent + (r[5].spent if r[5] else 0) for r in cases))
    return meta, cases, held


def _paired(groups):
    """Count mixed pairs without materializing the quadratic set of pairs."""
    win = tie = lose = 0
    for group in groups.values():
        lower_correct = lower_wrong = 0
        for _, (correct, wrong) in sorted(group.items()):
            win += lower_correct * wrong
            lose += lower_wrong * correct
            tie += correct * wrong
            lower_correct += correct
            lower_wrong += wrong
    total = win + lose + tie
    return dict(pairs=total, win=win, tie=tie, lose=lose,
                concordance=round((win + tie*.5)/total, 7) if total else None)


def score(cases, held, phase):
    from math import fsum
    losses, statuses, choices = defaultdict(list), Counter(), Counter()
    pairs = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: [0, 0])))
    total = errors = assessed_errors = 0
    comparisons, joint = {}, {}
    for (vote, _, _, paths, before, after), row in zip(cases, held, strict=True):
        item = before if phase == "before" else after
        if item is None or item.phase is None:
            continue
        path = paths[0 if phase == "before" else 1]
        total += 1
        error = int(vote != row.label)
        errors += error
        statuses[item.status] += 1
        if item.selected is None:
            continue
        assessed_errors += error
        choices[item.selected] += 1
        raw = item.scores
        single = "single" if ("single" in raw and
                              item.tables["single"].validation_loss < item.tables["path"].validation_loss) else "path"
        options = dict(path=raw["path"], single=raw[single], control=raw[item.control], selected=item.risk)
        if item.selected == "joint":
            options.update(joint=raw["joint"], matched=raw["matched"])
            _, sizes, wrong = joint.setdefault(path, (item.tables["joint"], [0]*4, [0]*4))
            sizes[item.cells["joint"]] += 1
            wrong[item.cells["joint"]] += error
        comparisons[path] = item.candidates
        for name, prob in options.items():
            losses[name].append((prob - error)**2)
            pairs[name][path][prob][error] += 1
    metrics = {k: dict(n=len(v), brier=round(fsum(v)/len(v), 9), **_paired(pairs[k]))
               for k, v in losses.items()}
    detail = None
    if joint:
        table, sizes, wrong = max(joint.values(), key=lambda x: sum(x[1]))
        detail = dict(table=table.to_dict(), test_counts=sizes, test_errors=wrong)
    return dict(total=total, errors=errors, assessed=sum(choices.values()), assessed_errors=assessed_errors,
                paths=len(comparisons), joint_paths=len(joint), largest_joint=detail,
                joint_errors=sum(sum(x[2]) for x in joint.values()),
                statuses=dict(sorted(statuses.items())), selected=dict(sorted(choices.items())),
                candidates=sum(comparisons.values()), metrics=metrics)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--trace", action="store_true", help="另输出逐条分支、验证计数和计分标签")
    parser.add_argument("--paired", action="store_true", help="用两组读数演示交互")
    parser.add_argument("--live", action="store_true", help="用 Agnes 摘录合成数值，最多四次请求")
    args = parser.parse_args()
    raw = (PROTOCOLS / "INTERACTION_PROTOCOL.md").read_text(encoding="utf8")
    if sha256(raw.encode()).hexdigest() != PROTOCOL:
        raise SystemExit("交互检验约定已变化")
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
    runs = [(dataset, run(dataset)) for dataset in ("magic", "digits", "banknote", "robot", "satellite")]
    for dataset, (meta, cases, held) in runs:
        phases = {p: score(cases, held, p) for p in ("before", "after")}
        print(json.dumps({dataset: dict(**meta, **phases)}, ensure_ascii=False))
        if args.trace:
            for (vote, _, _, _, before, after), row in zip(cases, held, strict=True):
                print(json.dumps(dict(dataset=dataset, uid=row.uid, vote=vote, truth=row.label,
                                      before=before.to_dict(), after=after.to_dict() if after else None),
                                 ensure_ascii=False))


if __name__ == "__main__":
    main()
