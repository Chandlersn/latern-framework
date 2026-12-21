"""A fixed four-partition matrix for comparing strategies on real tasks.

Development scores never see the test partition. Test labels are supplied once
at finalize time, so they cannot be used to add or remove dimensions. Every
strategy records coverage, cost, errors, search completeness and the model's
role separately.
"""

from dataclasses import dataclass, field

from .contracts import Exportable, PartitionIdentity, fingerprint, name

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

    def __post_init__(self):
        for value in (self.training, self.calibration, self.validation, self.test):
            if not isinstance(value, PartitionIdentity):
                raise TypeError("every partition must be a PartitionIdentity")
        name(self.version)
        sources = (self.training.source, self.calibration.source,
                   self.validation.source, self.test.source)
        if len(set(sources)) != len(sources):
            raise ValueError("the four partitions must come from different sources")

    @property
    def fingerprint(self):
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

    def __post_init__(self):
        name(self.strategy)
        if not isinstance(self.coverage, (int, float)) or not 0 <= self.coverage <= 1:
            raise ValueError("coverage must be between zero and one")
        for key in ("read_cost", "check_cost", "condition_cost",
                    "false_positive", "false_negative", "model_requests"):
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

    def __init__(self, split):
        if not isinstance(split, ExperimentSplit):
            raise TypeError("split must be an ExperimentSplit")
        self.split = split
        self._results = {}
        self._scores = None
        self._finalized = False

    def record(self, result):
        """Record a development result. Test labels are not accepted here."""
        if self._finalized:
            raise ValueError("a finalized matrix cannot accept results")
        if not isinstance(result, StrategyResult):
            raise TypeError("result must be a StrategyResult")
        if result.strategy in self._results:
            raise ValueError("a strategy can only be recorded once")
        self._results[result.strategy] = result
        return result

    def finalize(self, scores):
        """Inject test scores once and return the comparison report."""
        if self._finalized:
            raise ValueError("a matrix can only be finalized once")
        if not isinstance(scores, (tuple, list)) or not scores:
            raise ValueError("finalize needs test scores")
        if any(not isinstance(s, StrategyScore) for s in scores):
            raise TypeError("scores must contain StrategyScore values")
        by_strategy = {s.strategy: s for s in scores}
        if set(by_strategy) != set(self._results):
            raise ValueError("each recorded strategy needs exactly one test score")
        self._scores = by_strategy
        self._finalized = True
        comparison = []
        for strategy, result in self._results.items():
            score = by_strategy[strategy]
            comparison.append({
                "strategy": strategy,
                "coverage": result.coverage,
                "development": result.to_dict(),
                "test": score.to_dict(),
                "test_accuracy": score.accuracy,
                "total_cost": result.total_cost,
            })
        best = max(comparison, key=lambda item: (
            item["test"]["correct"], -item["total_cost"])) if comparison else None
        return {
            "split": self.split.fingerprint,
            "partition_version": self.split.version,
            "comparison": comparison,
            "best": best["strategy"] if best else None,
            "test_isolated": True,
            "model_cannot_write_answer": True,
        }
