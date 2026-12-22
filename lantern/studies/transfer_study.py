"""Learn a balance threshold, shrink a set of answers and reopen it for a new goal."""

from collections import Counter, defaultdict
from dataclasses import asdict
from itertools import chain, combinations, product

from lantern.studies.paths import REPORTS
from lantern.studies.lever import LEVER, lever_split
from lantern.discrete.packing import packed_question
from lantern.discrete.reprojection import Question, Reprojection, Summary
from lantern.discrete.threshold import THRESHOLD, validate_boundaries
from lantern.studies.publishing.transfer_report import render


FIELDS = ("左重", "左距", "右距")
WEIGHTS = tuple(str(n) for n in range(1, 6))
GOALS = WEIGHTS + ("move",)
EXTENDED = GOALS + ("left",)
BOOKS = {
    "one": ("3",),
    "odd": ("1", "3", "5"),
    "five": WEIGHTS,
    "exact": ("boundary",),
    "six": GOALS,
}


def partitions():
    # New split for this experiment. The previous lever model is never loaded.
    groups = {k: [] for k in ("train", "validation", "new_left", "new_right")}
    for row in chain.from_iterable(lever_split()):
        left, right = row.fields["左重"], row.fields["右重"]
        if right in (2, 4):
            split = "new_right"
        elif left == 2:
            split = "validation"
        elif left == 4:
            split = "new_left"
        else:
            split = "train"
        groups[split].append(row)
    return groups


def _point(row):
    return tuple(row.fields[k] for k in FIELDS)


def conflicts(rows):
    """Count pairs tied at the original setting but split by another observed setting."""
    groups = defaultdict(dict)
    for row in rows:
        groups[_point(row)][row.fields["右重"]] = row.label
    count, example = 0, None
    for a, b in combinations(sorted(groups), 2):
        x, y = groups[a], groups[b]
        if x[3] != y[3]:
            continue
        changed = next((k for k in (1, 5) if x[k] != y[k]), None)
        if changed is not None:
            count += 1
            if example is None:
                example = {"points": [a, b], "anchor": x[3], "setting": changed,
                           "answers": [x[changed], y[changed]]}
    return {"setups": len(groups), "pairs": count, "example": example}


def compile_questions(trial):
    if not trial.accepted:
        raise ValueError("未通过验证，不能据此生成摘要")
    questions = {
        str(w): Question(f"右重改为 {w}，挂点不动", THRESHOLD,
                         lambda facts, w=w: trial.predict(facts, w))
        for w in range(1, 6)
    }
    questions["move"] = Question("右重改为 3，右距改为 2", THRESHOLD,
                                 lambda facts: trial.predict({**facts, "右距": 2}, 3))
    questions["boundary"] = Question("原挂点的临界重量", THRESHOLD,
                                     lambda facts: str(trial.boundary.value(facts)))
    return Reprojection("lever/1-5/v1", {k: range(1, 6) for k in FIELDS}, questions)


def fit(train, validation):
    collisions = conflicts(train)
    if not collisions["pairs"]:
        raise ValueError("训练记录没有显示当前问题需要细分")
    trials = validate_boundaries(train, validation, LEVER, "右重")
    accepted = [t for t in trials if t.accepted]
    if len(accepted) != 1:
        raise ValueError("缺少唯一通过检验的临界关系，需要补充证据")
    trial = accepted[0]
    return compile_questions(trial), trial, collisions, trials


def _menu(engine):
    return [{"goals": book.goals, "states": book.states, "bits": book.bits, "answered": count}
            for book, count in engine.frontier(GOALS + ("boundary",), GOALS)]


def _actual(labels, point, target):
    a, x, y = point
    if target == "move":
        return labels[a, x, 3, 2]
    if target == "left":
        return labels[a, 2, 3, y]
    return labels[a, x, int(target), y]


def _summaries(engine, labels, books, targets=GOALS):
    totals, replay = {}, {}
    for name, goals in books.items():
        book = engine.partition(goals)
        initial = 0
        counts = {target: Counter(direct=0, reads=0, correct=0) for target in targets}
        for point in product(*engine.domains.values()):
            facts = dict(zip(FIELDS, point))
            capture = engine.acquire(goals, facts.__getitem__)
            token = capture.summary
            if token != engine.encode(facts, goals):
                raise ValueError("按需编码与完整读数不一致")
            initial += len(capture.trace)
            code = "".join(map(str, point))
            entry = {"code": token.code, "stored": book.signatures[token.code],
                     "initial": capture.trace, "queries": {}}
            for target in targets:
                answer = engine.ask(token, target, facts.__getitem__)
                actual = _actual(labels, point, target)
                if answer.conclusion != actual:
                    raise ValueError("精简后未能还原登记问题的正确答案")
                if engine.ask(answer.summary, target).conclusion != actual:
                    raise ValueError("补读后未能保留新答案")
                counts[target].update(direct=int(not answer.trace), reads=len(answer.trace), correct=1)
                # Replay only the evidence actually requested at each step.
                stages = [engine.audit(token, target, dict(answer.trace[:n]))
                          for n in range(len(answer.trace)+1)]
                entry["queries"][target] = {"answer": answer.conclusion, "trace": answer.trace,
                                             "possible": [[o.label for o in s.outcomes] for s in stages]}
            replay.setdefault(code, {})[name] = entry
        totals[name] = {"goals": goals, "states": book.states, "bits": book.bits,
                        "coverage": engine.coverage(goals, targets), "initial_reads": initial,
                        "by_goal": {k: dict(v) for k, v in counts.items()}}
    return totals, replay


def _extend(engine, trial, labels, original):
    # This goal is introduced *after* saving the six-answer codes.
    left = Question("右重改为 3，左距改为 2，右距不变", THRESHOLD,
                    lambda facts: trial.predict({**facts, "左距": 2}, 3))
    expanded = engine.extend({"left": left})
    question, packing = packed_question(expanded, EXTENDED, 32)
    expanded = expanded.extend({"adjusted": question})
    books = {"six": GOALS, "adjusted": ("adjusted",), "seven": EXTENDED}
    totals, replay = _summaries(expanded, labels, books, EXTENDED)
    if totals["adjusted"]["coverage"] + packing.loss != len(replay)*len(EXTENDED):
        raise ValueError("第七问的合并损失与回放不符")

    # Migrate each *previous* code without looking at the saved traces.
    # A fresh encoding is used only to check the result afterwards.
    histogram, after_answer = Counter(), Counter()
    for key, entries in original.items():
        old = Summary(engine.version, GOALS, entries["six"]["code"])
        facts = dict(zip(FIELDS, map(int, key)))
        step = expanded.ask(old, "adjusted", facts.__getitem__)
        new = expanded.retain(step.summary, ("adjusted",))
        if new.code != replay[key]["adjusted"]["code"]:
            raise ValueError("仅凭旧摘要和补读生成的新编码与独立编码不一致")
        histogram[len(step.trace)] += 1
        replay[key]["adjusted"]["migration"] = step.trace

        # Alternatively, wait until this question is actually asked. Its
        # answer completes the seven columns, so no source is needed to recode.
        first = expanded.ask(old, "left", facts.__getitem__)
        recoded = expanded.ask(first.summary, "adjusted")
        if recoded.trace or expanded.retain(recoded.summary, ("adjusted",)) != new:
            raise ValueError("用刚获得的答案重编失败")
        again = expanded.ask(new, "left")
        if again.conclusion is not None and again.conclusion != first.conclusion:
            raise ValueError("重编后回忆出了错误的答案")
        after_answer["recall" if again.conclusion is not None else "recheck"] += 1
        after_answer["first_reads"] += len(first.trace)
        after_answer["recoding_reads"] += len(recoded.trace)
    full = expanded.partition(EXTENDED)
    return {"summaries": totals, "upgrades_by_reads": dict(sorted(histogram.items())),
            "after_answer": dict(after_answer),
            "packing": {**asdict(packing), "signatures": full.signatures,
                        "multiplicity": [len(g) for g in full.groups]}}, replay


def run():
    parts = partitions()
    engine, trial, collisions, trials = fit(parts["train"], parts["validation"])
    # Freeze the memory comparison before inspecting either holdout.
    frontier = _menu(engine)
    question, packing = packed_question(engine, GOALS, 16)
    full = engine.partition(GOALS)
    engine = engine.extend({"packed": question})
    best_four = max((m for m in frontier if m["bits"] <= 4), key=lambda m: m["answered"])
    books = {**BOOKS, "menu": best_four["goals"], "packed": ("packed",)}
    scores = {}
    for name, rows in parts.items():
        correct = sum(trial.predict(r.fields, r.fields["右重"]) == r.label for r in rows)
        scores[name] = {"correct": correct, "total": len(rows)}
    labels = {tuple(r.fields[k] for k in LEVER): r.label for r in chain.from_iterable(parts.values())}
    summaries, replay = _summaries(engine, labels, books)
    if summaries["packed"]["coverage"] + packing.loss != len(replay)*len(GOALS):
        raise ValueError("编码的预测损失与回放不符")
    extension, more = _extend(engine, trial, labels, replay)
    for key in replay:
        replay[key].update(more[key])
    return {"source": LEVER.evidence, "fields": FIELDS, "collisions": collisions,
            "principle": asdict(THRESHOLD),
            "trials": [{**asdict(t), "expression": t.boundary.expression,
                        "accepted": t.accepted} for t in trials],
            "scores": scores, "frontier": frontier, "summaries": summaries, "extension": extension,
            "packing": {**asdict(packing), "signatures": full.signatures,
                        "multiplicity": [len(group) for group in full.groups]}}, replay


if __name__ == "__main__":
    report, replay = run()
    target = REPORTS / "TRANSFER.md"
    target.write_text(render(report, replay), encoding="utf-8")
    print(target)
