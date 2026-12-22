"""Compress the answers to declared questions; reopen only when they disagree."""

from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations, product
from types import MappingProxyType
from typing import Callable, Mapping

from .field_plan import Audit, FieldPlan
from ..theory import Principle


@dataclass(frozen=True)
class Question:
    text: str
    basis: Principle
    evaluate: Callable[[Mapping[str, int]], str]


@dataclass(frozen=True)
class Summary:
    """Only the code varies between records using the same codebook."""
    version: str
    goals: tuple[str, ...]
    code: int


@dataclass(frozen=True)
class Capture:
    status: str
    summary: Summary | None
    trace: tuple[tuple[str, int | None], ...]


@dataclass(frozen=True)
class Answer:
    status: str
    conclusion: str | None
    trace: tuple[tuple[str, int | None], ...]
    before: Audit
    summary: Summary


@dataclass(frozen=True)
class Partition:
    goals: tuple[str, ...]
    signatures: tuple[tuple[str, ...], ...]
    groups: tuple[tuple[tuple[int, ...], ...], ...]

    @property
    def states(self):
        return len(self.groups)

    @property
    def bits(self):
        return (self.states - 1).bit_length()


class Reprojection:
    """Compile model answers on an explicit grid, without a per-record cache.

    A code names an equivalence class of possible inputs. The shared table
    contains no row IDs, observed frequencies, test labels or source handles.
    """

    def __init__(self, version, domains, questions):
        if not isinstance(version, str) or not version.strip() or not questions or not domains:
            raise ValueError("需要版本、输入范围及目标问题")
        self.version = version
        self.domains = MappingProxyType({k: tuple(v) for k, v in domains.items()})
        self.questions = MappingProxyType(dict(questions))
        for domain in self.domains.values():
            if (not domain or any(type(v) is not int for v in domain)
                    or len(set(domain)) != len(domain)):
                raise ValueError("每项原始数据需要互不重复的整数取值")
        for key, q in self.questions.items():
            if (not isinstance(key, str) or not key or not isinstance(q, Question)
                    or not q.text or not isinstance(q.basis, Principle) or not callable(q.evaluate)):
                raise ValueError("每个问题需要名称、理论依据和计算方法")
        self._predictions = {}
        for point in product(*self.domains.values()):
            facts = MappingProxyType(dict(zip(self.domains, point)))
            answers = {key: q.evaluate(facts) for key, q in self.questions.items()}
            if any(not isinstance(v, str) or not v.strip() for v in answers.values()):
                raise ValueError("声明范围内须有明确的模型输出")
            self._predictions[point] = answers
        self._partition = lru_cache(maxsize=256)(self._split)
        self._compiled = lru_cache(maxsize=512)(self._compile)
        self._initial = lru_cache(maxsize=32)(self._compile_initial)

    def extend(self, questions):
        """Append new questions while retaining the meaning of every old code."""
        if self.questions.keys() & questions.keys():
            raise ValueError("已有问题不能在同一版编码中改写")
        extended = Reprojection(self.version, self.domains, {**self.questions, **questions})
        for point, original in self._predictions.items():
            if any(extended._predictions[point][k] != result for k, result in original.items()):
                raise ValueError("原有投影的结果已改变，需要重新编码")
        return extended

    def _split(self, goals):
        groups = {}
        for point, answers in self._predictions.items():
            signature = tuple(answers[k] for k in goals)
            groups.setdefault(signature, []).append(point)
        signatures = tuple(sorted(groups))
        return Partition(goals, signatures, tuple(tuple(groups[s]) for s in signatures))

    def partition(self, goals):
        requested = frozenset(goals)
        if not requested.issubset(self.questions):
            raise ValueError("目标问题尚未登记")
        return self._partition(tuple(k for k in self.questions if k in requested))

    def encode(self, facts, goals):
        """Full-information encoding. Initial acquisition costs are separate."""
        point = tuple(facts[k] for k in self.domains)
        if any(type(v) is not int for v in point) or point not in self._predictions:
            raise ValueError("原始状态不在当前输入范围内")
        book = self.partition(goals)
        signature = tuple(self._predictions[point][k] for k in book.goals)
        return Summary(self.version, book.goals, book.signatures.index(signature))

    def _compile_initial(self, goals):
        book = self.partition(goals)
        return FieldPlan._conditional(
            self.domains, ((p, str(i)) for i, group in enumerate(book.groups) for p in group))

    def acquire(self, goals, get, *, budget=None):
        """Only observe the fields needed to identify the requested summary."""
        book = self.partition(goals)
        result = self._initial(book.goals).read(get, budget=budget)
        token = None
        if result.conclusion is not None:
            token = Summary(self.version, book.goals, int(result.conclusion))
        return Capture(result.status, token, result.trace)

    def _check(self, summary):
        book = self.partition(summary.goals)
        if (summary.version != self.version or summary.goals != book.goals or
                type(summary.code) is not int or not 0 <= summary.code < book.states):
            raise ValueError("摘要版本、问题集合或编号不匹配")
        return book

    def _plan(self, summary, target):
        # Validate before the cache lookup. True, 1 and 1.0 compare equal.
        self._check(summary)
        if target not in self.questions:
            raise KeyError(target)
        return self._compiled(summary, target)

    def _compile(self, summary, target):
        points = self.partition(summary.goals).groups[summary.code]
        return FieldPlan._conditional(
            self.domains, ((p, self._predictions[p][target]) for p in points))

    def audit(self, summary, target, known=None):
        return self._plan(summary, target).audit({} if known is None else known)

    def _from_answers(self, evidence):
        book = self.partition(evidence)
        signature = tuple(evidence[k] for k in book.goals)
        return Summary(self.version, book.goals, book.signatures.index(signature))

    def retain(self, summary, goals):
        """Drop stored answers without recovering discarded data."""
        old = self._check(summary)
        evidence = dict(zip(old.goals, old.signatures[summary.code]))
        wanted = self.partition(goals)
        if not set(wanted.goals).issubset(evidence):
            raise ValueError("只能保留已有的答案，新增问题需先提问")
        return self._from_answers({k: evidence[k] for k in wanted.goals})

    def ask(self, summary, target, get=None, *, budget=None):
        """Answer without a source when possible. Reuse only the old signature.

        The caller must supply unchanged original facts, if available. A
        missing source, disagreement or insufficient budget never yields a guess.
        """
        if budget is not None and (type(budget) is not int or budget < 0):
            raise ValueError("读取预算应为非负整数")
        plan = self._plan(summary, target)
        before = plan.audit({})
        if get is None and before.conclusion is None:
            return Answer("needs_source", None, (), before, summary)
        result = plan.read(get, budget=budget)
        if result.conclusion is None:
            return Answer(result.status, None, result.trace, before, summary)
        # Refine the old class using the new answer, never by peeking at
        # which member of the class supplied the callback.
        old = self._check(summary)
        evidence = dict(zip(old.goals, old.signatures[summary.code]))
        evidence[target] = result.conclusion
        return Answer("resolved", result.conclusion, result.trace, before, self._from_answers(evidence))

    def coverage(self, goals, targets):
        """Number of input-question pairs determined by this summary alone."""
        book, targets = self.partition(goals), tuple(targets)
        return sum(len(group) for group in book.groups for k in targets
                   if len({self._predictions[p][k] for p in group}) == 1)

    def frontier(self, options, targets):
        """Best coverage at each fixed-length storage budget in the given menu."""
        options, targets = self.partition(options).goals, tuple(targets)
        winners = {}
        for n in range(len(options)+1):
            for subset in combinations(options, n):
                book = self.partition(subset)
                count = self.coverage(subset, targets)
                rank = (count, -book.states, -len(subset))
                if book.bits not in winners or rank > winners[book.bits][0]:
                    winners[book.bits] = rank, book
        previous = -1
        for bits in sorted(winners):
            rank, book = winners[bits]
            if rank[0] > previous:
                yield book, rank[0]
                previous = rank[0]
