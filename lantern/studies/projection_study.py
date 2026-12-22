"""Replay a frozen two-view check with full, fixed, adaptive and fallback reads.

Run with python -m lantern.projection_study. No external service or model is used.
"""

from argparse import ArgumentParser
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from itertools import product
import json
from time import perf_counter

from lantern.studies.paths import PROTOCOLS
from lantern.studies.budget_study import FILES, _schema, _unique
from lantern.discovery import propose
from lantern.framework import (Axis, ExperimentMatrix, ExperimentSplit, PartitionIdentity,
                        ProjectionTable, StrategyResult)
from lantern.framework.contracts import fingerprint
from lantern.studies.review_study import FILES as REGION_FILES, _regions


PROTOCOL = "3653cb6ee10b5e24f8eae955413f196863d5f9acb21bbb1c2feec8410745cdc2"
DATASETS = {
    "digits": ("pendigits.tra", "pendigits.tes", 16, "digit", "C5MG6K"),
    "satellite": ("sat.trn", "sat.tst", 36, "surface", "C55887"),
    "regions": ("segmentation.data", "segmentation.test", 19, "region_class", "C5GP4N"),
}
STRATEGIES = ("full", "fixed", "adaptive", "fallback")
CONTROLS = ("single", "observed_only")
WIDTH = 6
CODES = tuple(product((0, 1), repeat=WIDTH))


def _load(dataset):
    train_file, test_file, size, target, doi = DATASETS[dataset]
    url = "https://doi.org/10.24432/" + doi
    removed = {}
    if dataset == "regions":
        keys, train = _regions(train_file)
        other, test = _regions(test_file)
        if keys != other or len(keys) != size:
            raise ValueError("region field mismatch")
        schema = _schema(keys, target, url)
        versions = REGION_FILES
    else:
        schema = _schema((f"input_{i+1}" for i in range(size)), target, url)
        train, removed[train_file] = _unique(train_file, schema)
        test, removed[test_file] = _unique(test_file, schema)
        train, test = train.values(), test.values()
        versions = FILES

    def unique(rows, filename):
        records = {}
        for row in rows:
            vector = tuple(0.0 if v == 0 else v for v in row.fields.values())
            records.setdefault(fingerprint(vector), row)
        removed[filename] = removed.get(filename, 0) + len(rows) - len(records)
        return records

    source = unique(train, train_file)
    held = unique(test, test_file)
    removed["overlap"] = len(set(held).intersection(source))
    order = sorted(source)
    end = min(256, len(order) // 2)
    mid = end + (len(order) - end) // 2
    groups = tuple(map(tuple, (order[:end], order[end:mid], order[mid:], sorted(set(held) - set(source)))))
    files = (train_file,) * 3 + (test_file,)
    split = ExperimentSplit(*(PartitionIdentity(f, versions[f], fingerprint(ids))
                              for f, ids in zip(files, groups)), sample_ids=groups)
    fit, calibration, validation, test_ids = groups
    return (schema, split, [source[k] for k in fit], [source[k].fields for k in calibration],
            {k: source[k].fields for k in validation}, {k: held[k].fields for k in test_ids},
            lambda: {k: held[k].label for k in test_ids}, removed)


def _vote(counts):
    top = counts.most_common(2)
    return top[0][0] if top and (len(top) == 1 or top[0][1] > top[1][1]) else None


def _status(pair):
    if None in pair:
        return "unsupported"
    return "agreement" if pair[0] == pair[1] else "conflict"


def _token(pair):
    return json.dumps(pair, separators=(",", ":"))


@dataclass(frozen=True)
class _Plan:
    cuts: tuple
    views: tuple
    table: ProjectionTable
    empirical: dict
    pairs: dict

    def run(self, strategy, read):
        """Only the supplied one-axis reader can inspect a test input."""
        observed = {}

        def ask(i):
            if i in observed or len(observed) >= WIDTH:
                raise AssertionError("duplicate or over-budget read")
            observed[i] = read(i)
            return observed[i]

        state = None
        if strategy == "single":
            for i in range(0, WIDTH, 2):
                ask(i)
            return (self.views[0].get(tuple(observed.values())), None), observed
        if strategy == "adaptive":
            state = self.table.tree.evaluate(ask)
        elif strategy == "fixed":
            for i, axis in enumerate(self.table.axes):
                if axis.key in self.table.retained:
                    ask(i)
            state = self.table.state_for({self.table.axes[i].key: v for i, v in observed.items()})
        elif strategy in ("fallback", "observed_only"):
            for i in range(3):
                ask(i)
            if strategy == "fallback":
                state = self.table.state_for({self.table.axes[i].key: v for i, v in observed.items()})
            else:
                state = self.empirical.get(tuple(observed.values()))
        elif strategy != "full":
            raise ValueError("unknown strategy")
        if state is not None:
            return self.pairs[state], observed
        if strategy in ("fixed", "adaptive"):
            raise AssertionError("exact policy reached an unresolved leaf")
        for i in range(len(observed), WIDTH):
            ask(i)
        bits = tuple(observed.values())
        # Independent full reference: consult the two fitted views directly.
        return tuple(self.views[i].get(bits[i::2]) for i in range(2)), observed


def _fit(schema, train, calibration):
    entries = {}
    for candidate in propose(train, (), schema, relations=False, support=4):
        cut = candidate.rule
        if cut.op == "cut":
            entries.setdefault(cut.left, cut)
        if len(entries) == WIDTH:
            break
    if len(entries) != WIDTH:
        raise ValueError("not enough distinct licensed input fields")
    cuts = tuple(entries.values())

    def code(fields):
        return tuple(int(c.measure(fields) <= c.threshold) for c in cuts)

    counts = (defaultdict(Counter), defaultdict(Counter))
    for row in train:
        bits = code(row.fields)
        for i in range(2):
            counts[i][bits[i::2]][row.label] += 1
    views = tuple({key: _vote(votes) for key, votes in group.items()} for group in counts)
    frequencies = Counter(map(code, calibration))
    pairs = {bits: tuple(views[i].get(bits[i::2]) for i in range(2)) for bits in CODES}
    states = {bits: _token(pair) for bits, pair in pairs.items()}
    axes = tuple(Axis(c.left, f"{c.left} <= {c.threshold!r}") for c in cuts)
    table = ProjectionTable.compile(axes, states, frequencies=frequencies)
    observed = defaultdict(set)
    for bits in frequencies:
        observed[bits[:3]].add(states[bits])
    empirical = {key: next(iter(values)) for key, values in observed.items() if len(values) == 1}
    plan = _Plan(cuts, views, table, empirical, {_token(p): p for p in pairs.values()})
    mismatches = {s: sum(plan.run(s, bits.__getitem__)[0] != pairs[bits] for bits in CODES)
                  for s in STRATEGIES}
    return plan, mismatches, len(frequencies)


@dataclass
class _Run:
    pairs: dict
    predictions: dict
    reads: Counter
    axes: set
    dependencies: dict
    branches: Counter
    elapsed_ms: float

    @property
    def cost(self):
        return sum(n * count for n, count in self.reads.items())


def _execute(plan, strategy, inputs):
    start = perf_counter()
    pairs, predictions, reads, axes, dependencies = {}, {}, Counter(), set(), {}
    branches = Counter()
    for uid, fields in inputs.items():
        def read(index):
            cut = plan.cuts[index]
            return int(cut.measure(fields) <= cut.threshold)

        pair, trace = plan.run(strategy, read)
        pairs[uid] = pair
        predictions[uid] = pair[0] if strategy == "single" or _status(pair) == "agreement" else None
        reads[len(trace)] += 1
        axes.update(trace)
        dependencies[uid] = fingerprint((uid, tuple(trace.items())))
        branches[tuple(trace.items())] += 1
    return _Run(pairs, predictions, reads, axes, dependencies, branches,
                1000 * (perf_counter() - start))


def _audit_support(plan, run):
    """Post-score diagnostic. Only inspect the branch bits already acquired."""
    retained = reduced = 0
    examples = []
    for trace, count in sorted(run.branches.items()):
        values = {plan.table.axes[i].key: bit for i, bit in trace}
        proof = plan.table.minimal_support(values)
        if proof is None or not proof.optimal:
            raise AssertionError("incomplete support search")
        replay = {key: values[key] for key in proof.retained}
        if plan.table.state_for(replay) != proof.state:
            raise AssertionError("support failed replay")
        retained += count * len(replay)
        if len(replay) < len(values):
            reduced += count
            examples.append(dict(trace=values, retained=proof.retained, count=count,
                                 pair=plan.pairs[proof.state]))
    return dict(paid=run.cost, retained=retained, shorter_records=reduced,
                example=examples[0] if examples else None)


def _score(run, reference, labels, timing):
    answered = {uid for uid, value in run.predictions.items() if value is not None}
    correct = sum(run.predictions[k] == labels[k] for k in answered)
    conflicts = {k for k, p in run.pairs.items() if _status(p) == "conflict"}
    original = {k for k, p in reference.pairs.items() if _status(p) == "conflict"}
    differences = [k for k in labels if run.pairs[k] != reference.pairs[k]]
    stats = dict(correct=correct, wrong=len(answered) - correct, abstained=len(labels) - len(answered),
                 answered=len(answered), state_differences=len(differences),
                 changed_predictions=sum(run.predictions[k] != reference.predictions[k] for k in labels),
                 conflicts=len(conflicts), missed_conflicts=len(original - conflicts),
                 false_conflicts=len(conflicts - original), axis_reads=run.cost,
                 condition_checks=run.cost, read_histogram=dict(sorted(run.reads.items())),
                 dependencies=fingerprint(run.dependencies))
    if differences:
        changes = Counter((_status(reference.pairs[k]), _status(run.pairs[k])) for k in differences)
        stats["transitions"] = {a + "_to_" + b: n for (a, b), n in sorted(changes.items())}
        key = min(differences)
        stats["example"] = dict(sample=key, full=reference.pairs[key], actual=run.pairs[key])
    if timing:
        stats["elapsed_ms"] = round(run.elapsed_ms, 3)
    return stats


def evaluate(schema, split, train, calibration, validation, inputs, reveal_labels, *, timing=False):
    """Freeze the choice on validation. No scoring callback runs until every trace is sealed."""
    start = perf_counter()
    plan, mismatches, seen = _fit(schema, train, calibration)
    compile_ms = 1000 * (perf_counter() - start)
    development = {s: _execute(plan, s, validation) for s in STRATEGIES}
    costs = {s: 2 * run.cost for s, run in development.items()}
    complete = (plan.table.tree_complete and not any(mismatches.values())
                and all(run.pairs == development["full"].pairs for run in development.values()))
    selected = sorted(s for s in STRATEGIES if complete and costs[s] == min(costs.values()))
    matrix = ExperimentMatrix(split, strategies=STRATEGIES, samples=tuple(inputs),
                              budget=len(inputs) * WIDTH * 2, reference="full")
    protocol = fingerprint((PROTOCOL, matrix.protocol_digest, plan.cuts, plan.table.fingerprint,
                            plan.empirical, STRATEGIES, CONTROLS, selected))
    runs = {}
    for strategy in (*STRATEGIES, *CONTROLS):
        run = runs[strategy] = _execute(plan, strategy, inputs)
        if strategy in STRATEGIES:
            result = StrategyResult(strategy, sum(x is not None for x in run.predictions.values()) / len(inputs),
                                    read_cost=run.cost, condition_cost=run.cost,
                                    effective_axes=len(run.axes), search_complete=complete)
            matrix.record(result, predictions=run.predictions,
                          states={uid: _token(p) for uid, p in run.pairs.items()},
                          dependencies=run.dependencies)
    snapshot = matrix.snapshot()
    sealed = fingerprint((protocol, snapshot, [(s, runs[s].pairs, runs[s].dependencies) for s in CONTROLS]))
    labels = reveal_labels()
    comparison = matrix.finalize_labels(labels)
    if comparison["snapshot_digest"] != snapshot["digest"]:
        raise AssertionError("predictions changed during scoring")
    full, single = runs["full"], runs["single"]
    metrics = {s: _score(r, full, labels, timing) for s, r in runs.items()}
    withheld = Counter()
    for k, value in single.predictions.items():
        if value is not None and full.predictions[k] is None:
            withheld[_status(full.pairs[k]) + ("_correct" if value == labels[k] else "_wrong")] += 1
    report = dict(protocol=protocol, sealed=sealed, snapshot=snapshot,
                  partitions=[len(g) for g in split.sample_ids],
                  calibration_codes=seen, full_space_mismatches=mismatches,
                  cuts=[(c.left, c.threshold) for c in plan.cuts],
                  retained=plan.table.retained, tree_states=plan.table.tree_states,
                  validation_costs=costs, validation_selection=selected,
                  posthoc_support=_audit_support(plan, runs["adaptive"]),
                  withheld=dict(withheld), metrics=metrics, comparison=comparison)
    if timing:
        report["compile_ms"] = round(compile_ms, 3)
    return report


def run_study(dataset, *, timing=False):
    raw = (PROTOCOLS / "PROJECTION_STUDY_PROTOCOL.md").read_text(encoding="utf8")
    if sha256(raw.encode()).hexdigest() != PROTOCOL:
        raise ValueError("projection study protocol changed")
    *arguments, removed = _load(dataset)
    result = evaluate(*arguments, timing=timing)
    return {"dataset": dataset, "removed": removed, **result}


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=tuple(DATASETS))
    parser.add_argument("--timing", action="store_true")
    args = parser.parse_args()
    for dataset in (args.dataset,) if args.dataset else DATASETS:
        print(json.dumps(run_study(dataset, timing=args.timing), ensure_ascii=False))
