"""Round eight. Freeze a code before the next threshold is specified."""

from collections import Counter
import csv
from dataclasses import replace
from fractions import Fraction
from itertools import chain, product

from lantern.studies.paths import REPORTS
from lantern.discrete.future import ThresholdSpace
from lantern.studies.lever import LEVER
from lantern.discrete.separation import QuestionBank
from lantern.studies.study import DATA, MEASURES, METRIC_SCHEMA
from lantern.theory import hypotheses
from lantern.studies.transfer_study import FIELDS, fit, partitions


STEPS = tuple(range(1, 6))
POINTS = tuple(product(STEPS, repeat=3))
SHAPE_TARGETS = tuple(Fraction(i, 4) for i in range(8, 13))
CAPACITIES = (11, 16, 20, 24, 32)


def measurements(year):
    """Read only two original decimal fields. No species labels enter the experiment."""
    schema = replace(METRIC_SCHEMA, goal="比较同一鸟喙的长深比与一个待定的正数",
                     links={"shape": "沿用同一部位、单位相同的长度比。"})
    ratio, = (h for h in hypotheses(schema) if h.op == "ratio")
    values, missing = [], 0
    with DATA.open(encoding="utf8", newline="") as file:
        for row in csv.DictReader(file):
            if int(row["year"]) != year:
                continue
            a, b = row[MEASURES[ratio.left]], row[MEASURES[ratio.right]]
            if "NA" in (a, b):
                missing += 1
                continue
            values.append(Fraction(a)/Fraction(b))
    return tuple(values), missing


def _audit(book, values, required):
    """Sweep all endpoints, observed points and intervening open intervals."""
    ends = {v for r in book.regions for v in (r.low, r.high) if v}
    points = sorted(ends.union(required, values))
    probes = set(points)
    probes.update((a+b)/2 for a, b in zip(points, points[1:]))
    probes.update((points[0]/2, 2*points[-1]))
    rows = [(book.encode(v), v) for v in values]
    worst = 0
    for t in probes:
        answers = [book.compare(i, t) for i in range(book.states)]
        misses = 0
        for i, value in rows:
            if answers[i] is None:
                misses += 1
            elif answers[i] != (value > t) - (value < t):
                raise AssertionError("直接作答出现错误")
        if t in required and misses:
            raise AssertionError("精简损害了已登记问题")
        worst = max(worst, misses)
    risk = book.burden(values)
    if worst != risk.worst:
        raise AssertionError("最坏情形与逐段核对结果不符")
    return risk


def _profiles(space):
    return {k: space.fit(k) for k in CAPACITIES}


def _ratios():
    # Freeze the complete set of candidates before loading either later year.
    data = {2007: measurements(2007)}
    training = ThresholdSpace(data[2007][0], SHAPE_TARGETS)
    books = _profiles(training)
    # This is a follow-up to the observed 20 -> 24 regression. Both variants
    # still fit exclusively on 2007, and later years are reused for diagnosis.
    protected = ThresholdSpace(data[2007][0], SHAPE_TARGETS, preserve=books[20])
    safe = {k: protected.fit(k) for k in (24, 32)}
    for book in safe.values():
        book.collapse(books[20])
    for year in (2008, 2009):
        data[year] = measurements(year)
    risks = {year: {k: _audit(book, values, SHAPE_TARGETS) for k, book in books.items()}
             for year, (values, _) in data.items()}
    protected_risks = {
        y: {k: _audit(book, v, SHAPE_TARGETS) for k, book in safe.items()}
        for y, (v, _) in data.items()}
    witness = risks[2008][24].witness
    old_count = sum(books[20].compare(books[20].encode(x), witness) is None for x in data[2008][0])
    counts = Counter(books[20].encode(v) for v in data[2007][0])
    old_max = risks[2007][20].worst
    # Retrospective benchmarks only. They never update the frozen codebook.
    retrospective = {y: ThresholdSpace(v, SHAPE_TARGETS).fit(16).burden(v).worst
                     for y, (v, _) in data.items()}
    return {"risks": risks, "states": {k: b.states for k, b in books.items()},
            "missing": {y: m for y, (_, m) in data.items()}, "retrospective": retrospective,
            "protected": protected_risks, "safe_states": {k: b.states for k, b in safe.items()},
            "next": protected.at_most(old_max-1).states, "max_groups": sum(
                n == old_max and not books[20].regions[i].exact for i, n in counts.items()),
            "old_at_witness": old_count}


def _thresholds(trial):
    critical = tuple(trial.boundary.value(dict(zip(FIELDS, p))) for p in POINTS)
    space = ThresholdSpace(critical, STEPS, finite=True)
    books = _profiles(space)
    risks = {k: _audit(book, critical, STEPS) for k, book in books.items()}
    halves = tuple(Fraction(i, 2) for i in (3, 5, 7, 9))
    return {"states": {k: b.states for k, b in books.items()}, "risks": risks,
            "halves": {k: tuple(sum(b.compare(b.encode(v), t) is None for v in critical)
                                for t in halves) for k, b in books.items()},
            "next": space.at_most(risks[16].worst-1).states,
            "exact": space.at_most(0).states}


def settings():
    """Question name, right load, optional replacement left and right distances."""
    for w in STEPS:
        yield f"原{w}", (w, None, None)
    for arm in ("右", "左"):
        for w, d in product(STEPS, repeat=2):
            yield f"{arm}{w}{d}", (w, d if arm == "左" else None, d if arm == "右" else None)


def _place(point, setting):
    a, x, y = point
    w, change_x, change_y = setting
    return a, change_x or x, w, change_y or y


def _columns(trial):
    def predict(a, x, w, y):
        return trial.predict(dict(zip(FIELDS, (a, x, y))), w)
    return {name: tuple(predict(*_place(p, s)) for p in POINTS) for name, s in settings()}


def _verify(policy, actual):
    lengths, used, examples = Counter(), set(), {}
    for i, point in enumerate(POINTS):
        visit = policy.root.follow(lambda k: actual[k][i])
        if visit.row != i:
            raise AssertionError("提问路径未能定位原始摆放")
        lengths[len(visit.trace)] += 1
        used.update(k for k, _ in visit.trace)
        if point in ((1, 1, 1), (2, 3, 3), (2, 4, 4)):
            left = set(range(len(POINTS)))
            trace = []
            for key, answer in visit.trace:
                left = {j for j in left if actual[key][j] == answer}
                trace.append((key, answer, len(left)))
            examples[point] = trace
    if (max(lengths) != policy.depth or sum(k*v for k, v in lengths.items()) != policy.total
            or used != set(policy.pools[0])):
        raise AssertionError("重放时的实际用题与规划不符")
    return {"lengths": dict(sorted(lengths.items())), "examples": examples,
            "depth": policy.depth, "total": policy.total, "pools": policy.pools}


def _routes(trial, rows):
    columns = _columns(trial)
    bank = QuestionBank(columns)
    fixed = bank.fixed()
    best = bank.adaptive()
    curve = bank.frontier()

    # Only the simulator has the underlying row. The policy receives one
    # three-way response per chosen question, from the original data file.
    labels = {tuple(r.fields[k] for k in LEVER): r.label for r in rows}
    actual = {name: tuple(labels[_place(p, s)] for p in POINTS) for name, s in settings()}
    if actual != columns:
        raise AssertionError("理论预测与天平原始记录有分歧")
    for solution in fixed.solutions:
        if len(set(zip(*(actual[k] for k in solution)))) != len(POINTS):
            raise AssertionError("固定题集仍合并了不同摆放")
    # Reconstruct a tree for each point independently of the constrained search,
    # and replay every branch against the labels rather than the model.
    checked = {}
    for keys, total in curve.options:
        policy = QuestionBank({k: columns[k] for k in keys}).adaptive()
        if (policy.depth, policy.total, len(policy.pools[0])) != (curve.depth, total, len(keys)):
            raise AssertionError("指定题库上的独立规划与总开销不一致")
        checked[len(keys)] = _verify(policy, actual)
    if curve.options[-1][1] != best.total or len(curve.options[-1][0]) != len(best.pools[0]):
        raise AssertionError("两种方法得到的最优题库不一致")
    families = {family: len(set(zip(*(v for k, v in actual.items() if k[0] in family))))
                for family in ("原", "右", "左", "原右", "原左", "右左", "原右左")}
    return {"settings": len(columns), "distinct": len(bank.names), "families": families,
            "fixed": fixed, "small": checked[fixed.questions], "best": _verify(best, actual),
            "curve": curve}


def run():
    parts = partitions()
    _, trial, *_ = fit(parts["train"], parts["validation"])
    return {"thresholds": _thresholds(trial), "ratios": _ratios(),
            "routes": _routes(trial, chain.from_iterable(parts.values()))}


if __name__ == "__main__":
    from lantern.studies.publishing.future_report import render
    target = REPORTS / "FUTURE.md"
    target.write_text(render(run()), encoding="utf-8")
    print(target)
