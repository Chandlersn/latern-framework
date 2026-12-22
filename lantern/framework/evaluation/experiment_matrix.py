"""A fixed four-partition matrix for comparing strategies on real tasks.

Development scores never see the test partition. Test labels are supplied once
at finalize time, so they cannot be used to add or remove dimensions. Every
strategy records coverage, cost, errors, search completeness and the model's
role separately.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from ..contracts import Exportable, PartitionIdentity, fingerprint, name, names, same, scalar

PARTITION_ROLES = ("training", "calibration", "validation", "test")
_MODEL_ROLES = ("none", "observe", "extract", "rank")


@dataclass(frozen=True)
class ExperimentSplit(Exportable):
    """Identities of the four frozen partitions of one experiment."""

    training: PartitionIdentity
    calibration: PartitionIdentity
    validation: PartitionIdentity
    test: PartitionIdentity
    version: str = "1"
    # Keep row IDs private. Their sorted fingerprints are checked against the
    # four public partition identities before permitting a shared source.
    sample_ids: tuple[tuple[str, ...], ...] = field(default=(), repr=False, metadata={"private": True})

    def __post_init__(self):
        for value in (self.training, self.calibration, self.validation, self.test):
            if not isinstance(value, PartitionIdentity):
                raise TypeError("every partition must be a PartitionIdentity")
        name(self.version)
        sources = (self.training.source, self.calibration.source,
                   self.validation.source, self.test.source)
        if not isinstance(self.sample_ids, tuple):
            raise TypeError("sample_ids must be a tuple in partition order")
        if self.sample_ids:
            if len(self.sample_ids) != len(PARTITION_ROLES):
                raise ValueError("all four sample manifests are required")
            seen = set()
            groups = tuple(tuple(sorted(names(ids))) for ids in self.sample_ids)
            for role, ids in zip(PARTITION_ROLES, groups):
                if not ids or not seen.isdisjoint(ids):
                    raise ValueError("partition sample identifiers must be nonempty and disjoint")
                if self.identity_for(role).fingerprint != fingerprint(ids):
                    raise ValueError("partition fingerprint differs from its sample manifest")
                seen.update(ids)
            object.__setattr__(self, "sample_ids", groups)
        elif len(set(sources)) != len(sources):
            raise ValueError("the four partitions must come from different sources")

    @property
    def fingerprint(self):
        if self.sample_ids:
            return fingerprint((self, "disjoint_sample_ids"))
        return fingerprint(self)

    def identity_for(self, role):
        if role not in PARTITION_ROLES:
            raise ValueError("unknown partition role")
        return getattr(self, role)


@dataclass(frozen=True)
class StrategyResult(Exportable):
    """Development-time measurements for one strategy. No test labels here."""

    strategy: str
    coverage: float
    read_cost: int = 0
    check_cost: int = 0
    condition_cost: int = 0
    false_positive: int = 0
    false_negative: int = 0
    search_complete: bool = True
    model_requests: int = 0
    model_role: str = "none"
    measure: str = field(default="", metadata={"optional": True})
    effective_axes: int = 0

    def __post_init__(self):
        name(self.strategy)
        if type(self.coverage) not in (int, float) or not 0 <= self.coverage <= 1:
            raise ValueError("coverage must be between zero and one")
        if type(self.search_complete) is not bool:
            raise ValueError("search_complete must be a boolean")
        for key in ("read_cost", "check_cost", "condition_cost",
                    "false_positive", "false_negative", "model_requests", "effective_axes"):
            value = getattr(self, key)
            if type(value) is not int or value < 0:
                raise ValueError(f"{key} must be a non-negative integer")
        if self.model_role not in _MODEL_ROLES:
            raise ValueError("unknown model role")
        if not isinstance(self.measure, str):
            raise TypeError("measure must be text")

    @property
    def total_cost(self):
        return self.read_cost + self.check_cost + self.condition_cost

    @property
    def fingerprint(self):
        return fingerprint(self)


@dataclass(frozen=True)
class StrategyScore(Exportable):
    """Final test-partition score, injected only at finalize time."""

    strategy: str
    correct: int
    total: int
    false_positive: int = 0
    false_negative: int = 0

    def __post_init__(self):
        name(self.strategy)
        if type(self.total) is not int or self.total < 0:
            raise ValueError("total must be a non-negative integer")
        if type(self.correct) is not int or not 0 <= self.correct <= self.total:
            raise ValueError("correct must be within total")
        for key in ("false_positive", "false_negative"):
            if type(getattr(self, key)) is not int or getattr(self, key) < 0:
                raise ValueError(f"{key} must be a non-negative integer")

    @property
    def accuracy(self):
        return self.correct / self.total if self.total else None


class ExperimentMatrix:
    """Hold a fixed split and development results until a single final scoring."""

    def __init__(self, split, *, strategies=(), samples=(), budget=None, reference=None):
        if not isinstance(split, ExperimentSplit):
            raise TypeError("split must be an ExperimentSplit")
        self._split = split
        self._strategies = tuple(sorted(names(strategies)))
        self._samples = tuple(sorted(names(samples)))
        if self._strategies or self._samples or budget is not None:
            if not self._strategies or not self._samples or type(budget) is not int or budget < 0:
                raise ValueError("a frozen experiment requires strategies, samples and a budget")
        self._budget = budget
        if split.sample_ids and self._samples != split.sample_ids[-1]:
            raise ValueError("test sample IDs must match the split manifest")
        if reference is not None and reference not in self._strategies:
            raise ValueError("reference must name a frozen strategy")
        self._reference = reference
        self._states = {}
        self._dependencies = {}
        self._predictions = {}
        self._results = {}
        self._scores = None
        self._finalized = False

    @property
    def split(self):
        return self._split

    @property
    def protocol_digest(self):
        if not self._samples:
            return None
        spec = (self.split, self._strategies, self._samples, self._budget,
                "accuracy-coverage-axes-cost-v1", "abstentions_count_as_misses")
        if self._reference is not None:
            spec += ("preserve_reference_states_v1", self._reference)
        if self.split.sample_ids:
            spec += ("disjoint_sample_ids",)
        return fingerprint(spec)

    def record(self, result, *, predictions=None, states=None, dependencies=None):
        """Record a development result. Test labels are not accepted here."""
        if self._finalized:
            raise ValueError("a finalized matrix cannot accept results")
        if not isinstance(result, StrategyResult):
            raise TypeError("result must be a StrategyResult")
        if result.strategy in self._results:
            raise ValueError("a strategy can only be recorded once")
        if self._reference is None and (states is not None or dependencies is not None):
            raise ValueError("state comparisons require a reference strategy")
        if self._samples:
            if result.strategy not in self._strategies or result.total_cost > self._budget:
                raise ValueError("strategy or cost outside the frozen experiment")
            if not isinstance(predictions, Mapping) or set(predictions) != set(self._samples):
                raise ValueError("predictions must cover the frozen sample ids, use None to abstain")
            frozen = tuple(
                None if predictions[s] is None else scalar(predictions[s]) for s in self._samples)
            if self._reference is not None:
                for items in (states, dependencies):
                    if not isinstance(items, Mapping) or set(items) != set(self._samples):
                        raise ValueError("states and dependency digests must cover every sample")
                decisions = tuple(name(states[s]) for s in self._samples)
                trace = fingerprint(tuple(name(dependencies[s]) for s in self._samples))
                self._states[result.strategy] = decisions
                self._dependencies[result.strategy] = trace
            self._predictions[result.strategy] = frozen
        elif predictions is not None:
            raise ValueError("freeze sample identities before recording predictions")
        self._results[result.strategy] = result
        return result

    def snapshot(self):
        """Commit to complete predictions, execution traces and costs before scoring."""
        if not self._samples or set(self._results) != set(self._strategies):
            raise ValueError("all frozen strategies must have predictions before sealing")
        digests = {
            key: {"prediction": fingerprint(self._predictions[key]),
                  "states": fingerprint(self._states[key]) if key in self._states else None,
                  "dependencies": self._dependencies.get(key),
                  "measurements": self._results[key].fingerprint}
            for key in self._strategies}
        return {"strategies": digests, "digest": fingerprint((self.protocol_digest, digests))}

    def _differences(self, key):
        reference = self._reference
        return sum(not same(left, right) or a != b
                   for left, right, a, b in zip(self._predictions[key], self._predictions[reference],
                                                self._states[key], self._states[reference]))

    def finalize(self, scores):
        """Inject test scores once and return the comparison report."""
        if self._samples:
            raise ValueError("frozen experiments require finalize_labels")
        return self._compare(scores)

    def finalize_labels(self, labels):
        """Score previously frozen predictions, with abstentions in the denominator."""
        if self._finalized:
            raise ValueError("a matrix can only be finalized once")
        if not self._samples or set(self._results) != set(self._strategies):
            raise ValueError("all frozen strategies must have predictions before scoring")
        if not isinstance(labels, Mapping) or set(labels) != set(self._samples):
            raise ValueError("labels must cover exactly the frozen sample ids")
        expected = tuple(scalar(labels[s]) for s in self._samples)
        return self._compare([
            StrategyScore(key, sum(same(got, want) for got, want in zip(predicted, expected)),
                          len(expected),
                          sum(got is True and want is False for got, want in zip(predicted, expected)),
                          sum(got is False and want is True for got, want in zip(predicted, expected)))
            for key, predicted in self._predictions.items()
        ])

    def _compare(self, scores):
        if self._finalized:
            raise ValueError("a matrix can only be finalized once")
        if not isinstance(scores, (tuple, list)) or not scores:
            raise ValueError("finalize needs test scores")
        if any(not isinstance(s, StrategyScore) for s in scores):
            raise TypeError("scores must contain StrategyScore values")
        by_strategy = {s.strategy: s for s in scores}
        if len(by_strategy) != len(scores) or set(by_strategy) != set(self._results):
            raise ValueError("each recorded strategy needs exactly one test score")
        if len({s.total for s in scores}) != 1:
            raise ValueError("incomparable sample totals")
        self._scores = by_strategy
        self._finalized = True
        comparison = []
        for strategy, result in sorted(self._results.items()):
            score = by_strategy[strategy]
            predictions = self._predictions.get(strategy)
            comparison.append({
                "strategy": strategy,
                "coverage": (sum(x is not None for x in predictions) / len(predictions)
                             if predictions is not None else result.coverage),
                "prediction_digest": fingerprint(predictions) if predictions is not None else None,
                "development": result.to_dict(),
                "test": score.to_dict(),
                "test_accuracy": score.accuracy,
                "total_cost": result.total_cost,
                **({"reference_differences": self._differences(strategy)}
                   if self._reference is not None else {}),
            })
        winners = []
        if not scores[0].total:
            status = "no_data"
        elif not all(r.search_complete for r in self._results.values()):
            status = "incomplete"
        else:
            def rank(item):
                return (item["test_accuracy"], item["coverage"],
                        -item["development"]["effective_axes"], -item["total_cost"])
            eligible = [item for item in comparison if not item.get("reference_differences")]
            top = max(map(rank, eligible))
            winners = [item["strategy"] for item in eligible if rank(item) == top]
            status = "winner" if len(winners) == 1 else "tie"
        return {
            "split": self.split.fingerprint,
            "partition_version": self.split.version,
            "comparison": comparison,
            "status": status, "leaders": winners,
            "best": winners[0] if len(winners) == 1 else None,
            "protocol_digest": self.protocol_digest,
            "snapshot_digest": self.snapshot()["digest"] if self._samples else None,
            "reference": self._reference,
            "split_basis": "disjoint_sample_ids" if self.split.sample_ids else "declared_sources",
            "separate_test_source": all(self.split.test.source != self.split.identity_for(role).source
                                        for role in PARTITION_ROLES[:-1]),
            "score_basis": "frozen_predictions" if self._samples else "reported_aggregates",
            "test_isolated": True if self._samples else None,
            "model_cannot_write_answer": None,
        }
