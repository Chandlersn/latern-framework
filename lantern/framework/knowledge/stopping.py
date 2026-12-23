"""Bounded checks of candidate answers against joint, local full reviews."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
from itertools import product
from math import prod

from ..contracts import Exportable, Value, fingerprint, frozen, name, names, same, scalar, scalar_key
from ..engine import Lantern
from .questioning import BudgetQuestion, QuestionScore, budget_question, rank_questions
from .replay import ReplayTable, review_case


def _competing_inputs(rules, axes):
    """A missing parent can mask a competing producer of an intermediate key."""
    producers = Counter(axes)
    producers.update(rule.output for rule in rules)
    return any(producers[key] > 1 for rule in rules for key in rule.inputs)


@dataclass(frozen=True)
class StopPolicy(Exportable):
    """Host declaration of finite reading domains. None means an unavailable reading."""
    domains: Mapping[str, tuple[Value | None, ...]]
    basis: str
    required: tuple[str, ...] = ()
    max_cases: int = 128
    next_question: str = "paths"
    reuse_cases: bool = False

    def __post_init__(self):
        name(self.basis)
        if type(self.reuse_cases) is not bool:
            raise TypeError("reuse_cases must be a boolean")
        if self.next_question not in ("paths", "cost", "contrast", "budget"):
            raise ValueError("next_question must be paths, cost, contrast or budget")
        if type(self.max_cases) is not int or self.max_cases < 1:
            raise ValueError("max_cases must be a positive integer")
        if not isinstance(self.domains, Mapping):
            raise TypeError("expected a mapping of finite reading domains")
        domains = {}
        for key, values in self.domains.items():
            if not isinstance(values, (list, tuple)) or not values:
                raise ValueError("each declared domain must be a nonempty sequence")
            values = tuple(None if v is None else scalar(v) for v in values)
            if len({scalar_key(v) for v in values}) != len(values):
                raise ValueError("duplicate reading in domain")
            domains[name(key)] = values
        object.__setattr__(self, "domains", frozen(domains))
        object.__setattr__(self, "required", names(self.required))


@dataclass(frozen=True)
class StopAttempt(Exportable):
    after_cycle: int
    status: str
    unread: tuple[str, ...]
    cases: int | None = None
    evaluated: int = 0
    possible_support: bool | None = None
    reference_status: str | None = None
    conflict: tuple[str, ...] = ()
    hypothetical: Mapping[str, Value | None] | None = None
    question: str | None = None
    selection: str | None = None
    ranking: tuple[QuestionScore, ...] = ()
    risks: int | None = None
    forecast: BudgetQuestion | None = None
    reused: int = 0


@dataclass(frozen=True)
class StopReview(Exportable):
    basis: str
    policy_digest: str
    required: tuple[str, ...]
    unmet: tuple[str, ...]
    attempts: tuple[StopAttempt, ...]
    stopped_early: bool
    next_question: str = "paths"
    reuse_cases: bool = False


class _StopGuard:
    """One projection's veto over available-only stopping, never a source of answers."""

    def __init__(self, policy, request, axes, rules, pure, preferred, plan):
        if type(policy) is not StopPolicy:
            raise TypeError("expected a StopPolicy")
        eligible = {a.key for a in axes}
        if not set(policy.required) <= eligible:
            raise ValueError("required checks must be eligible observation axes")
        if not set(policy.domains) <= {a.key for a in request.axes}:
            raise ValueError("domain for an undeclared observation")
        self.policy = policy
        self.required = policy.required
        # Preserve the identity of previously issued default-policy receipts.
        identity = policy.to_dict()
        if policy.next_question == "paths":
            del identity["next_question"]
        if not policy.reuse_cases:
            del identity["reuse_cases"]
        self.table = ReplayTable(plan) if policy.reuse_cases else None
        self.digest = fingerprint(("clis-stopping-v2", identity))
        self.task = request.task()
        self.facts = {k: v for k, v in request.facts.items() if k in eligible}
        self.pure = pure
        self.attempts = []
        self.remaining = min(policy.max_cases, request.limits.search_limit)
        self.states_left = request.limits.search_limit
        # Independent reference runs never use the live reader, proposer, model,
        # memory, host runtime, stop guard, or adaptive ordering callback.
        self.reference = Lantern(axes, rules, version=self.digest, preferred_axes=preferred)
        self.limits = replace(request.limits, review="all", read_budget=None)

    def report(self, result):
        self.table = None
        known = {k for cycle in result.cycles for k, obs in cycle.observed.items()
                 if obs.status == "known"}
        unmet = tuple(k for k in self.required if k not in known)
        stopped = (result.status == "resolved" and bool(self.attempts)
                   and self.attempts[-1].status == "stable" and not unmet)
        return StopReview(self.policy.basis, self.digest, self.required, unmet,
                          tuple(self.attempts), stopped, self.policy.next_question, self.policy.reuse_cases)

    def assess(self, cycle, audits, known, unavailable, answers, costs, budget, sources):
        attempt = self._evaluate(cycle, audits, known, unavailable, answers, costs, budget, sources)
        self.attempts.append(attempt)
        return attempt

    def _evaluate(self, cycle, audits, known, unavailable, answers, costs, budget, sources):
        paths = [path for audit in audits for path in audit.paths]
        axes = {k for p in paths for k in p.route.observations}
        unread = tuple(sorted(axes.difference(known, unavailable)))
        domains = self.policy.domains
        if not unread or not set(unread).isdisjoint(self.facts):
            return StopAttempt(cycle, "check_available", unread)
        if any(k not in domains for k in unread):
            return StopAttempt(cycle, "missing_domain", unread)
        if (any(k in domains and not any(same(v, x) for x in domains[k])
                for k, v in known.items())
                or any(k in domains and None not in domains[k] for k in unavailable)):
            return StopAttempt(cycle, "outside_domain", unread)
        keys = {k for p in paths for k in p.route.rules}
        if not keys <= self.pure:
            return StopAttempt(cycle, "unapproved_replay", unread)
        if len(keys) > self.limits.checks:
            return StopAttempt(cycle, "check_limit", unread)
        rules = tuple(rule for k, rule in self.reference.rules.items() if k in keys)
        count = prod(len(domains[k]) for k in unread)
        fixed = {**known, **dict.fromkeys(unavailable)}

        def completions():
            for values in product(*(domains[k] for k in unread)):
                yield values, {**fixed, **dict(zip(unread, values))}

        if self.table is not None:
            self.table.bind(rules, answers, sources)
            fits = self.table.fits(count, self.remaining, completions)
        else:
            fits = count <= self.remaining
        if not fits:
            return StopAttempt(cycle, "case_limit", unread, count)
        mode = self.policy.next_question
        if mode != "paths":
            if len(costs) < 2:
                mode = "no_choice"
            elif _competing_inputs(rules, axes):
                mode = "shared_intermediate"
        witness = None
        rows, certificates = [], []
        supported = {p.route for p in paths if p.status == "supported"}
        extra = False
        fresh = reused = 0
        for values, world in completions():
            case = self.table.get(world) if self.table is not None else None
            if case is None:
                self.remaining -= 1
                fresh += 1
                try:
                    case = review_case(self.reference, self.task, self.facts, self.limits, rules, answers, world)
                except Exception:
                    # Failure on a hypothetical input is not a fact about live data.
                    return StopAttempt(cycle, "reference_error", unread, count, fresh, reused=reused)
                if case.status not in ("resolved", "conflict"):
                    return StopAttempt(cycle, "inconclusive", unread, count, fresh,
                                       reference_status=case.status, reused=reused)
                if self.table is not None:
                    self.table.remember(world, case)
            else:
                reused += 1
            if case.possible:
                return StopAttempt(cycle, "possible_conflict", unread, count, fresh, reused=reused,
                                   reference_status=case.status, conflict=case.possible,
                                   hypothetical=frozen(dict(zip(unread, values))), selection="possible_conflict")
            if case.changed and witness is None:
                witness = StopAttempt(cycle, "counterexample", unread, count, fresh, reused=reused,
                                      reference_status=case.status, conflict=case.conflict,
                                      hypothetical=frozen(dict(zip(unread, values))), selection=mode)
                if mode == "cost":
                    return replace(witness, question=min(costs, key=lambda k: (costs[k], k)))
                if mode not in ("contrast", "budget"):
                    return witness
            if mode in ("contrast", "budget"):
                rows.append((values, case.changed))
                if mode == "budget":
                    certificates.append(case.certificates(paths) if case.changed else ())
            extra |= not case.supported.issubset(supported)
        if witness is not None:
            witness = replace(witness, evaluated=fresh, reused=reused, risks=sum(risk for _, risk in rows))
            if mode == "budget":
                forecast = budget_question(unread, rows, costs, certificates, budget,
                                           self.limits.rounds - cycle, self.states_left)
                self.states_left -= forecast.states
                reason = "budget" if forecast.axis else "no_progress"
                if forecast.settled is None:
                    reason = "search_limit"
                return replace(witness, question=forecast.axis, selection=reason, forecast=forecast)
            ranking = rank_questions(unread, rows, costs)
            chosen = ranking[0].axis if ranking[0].pairs else None
            return replace(witness, ranking=ranking, question=chosen,
                           selection="contrast" if chosen else "no_contrast")
        return StopAttempt(cycle, "stable", unread, count, fresh, possible_support=extra, reused=reused)
