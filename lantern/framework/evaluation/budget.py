"""Allocate a shared reading budget using earlier, disjoint challenge outcomes."""

from dataclasses import dataclass, field, replace
from fractions import Fraction
from typing import Mapping

from ...discovery import Record
from ..reasoning.challenge import Challenge
from ..contracts import Exportable, Limits, Observation, Task, fingerprint, frozen, name
from ..reasoning.contrast import Contrast
from .conditions import ConditionCandidate
from .interaction import InteractionFit, InteractionReport
from ..reasoning.session import InquirySession


def _private():
    return field(repr=False, compare=False, metadata={"private": True})


@dataclass(frozen=True)
class ReviewHistory(Exportable):
    assessed: int = 0
    errors: int = 0
    detected: int = 0
    false_alarms: int = 0

    def add(self, error, warning):
        return ReviewHistory(self.assessed + 1, self.errors + error,
                             self.detected + (error and warning),
                             self.false_alarms + (not error and warning))


@dataclass(frozen=True)
class ReviewOffer(Exportable):
    status: str
    question: str | None = None
    cost: int | None = None
    group: str | None = None
    history: ReviewHistory | None = None
    _path_fingerprint: str | None = field(default=None, repr=False, compare=False,
                                          metadata={"private": True})

    def __post_init__(self):
        if not isinstance(self.status, str) or not self.status.strip():
            raise ValueError("复查报价状态不能为空")
        if self.cost is not None and (type(self.cost) is not int or self.cost < 0):
            raise ValueError("复查报价成本必须是非负整数或 None")
        for label, value in (("question", self.question), ("group", self.group)):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{label} must be non-empty text or None")
        if self.history is not None and not isinstance(self.history, ReviewHistory):
            raise TypeError("history must be a ReviewHistory or None")

    @property
    def path_fingerprint(self):
        return self._path_fingerprint or fingerprint({
            "status": self.status,
            "question": self.question,
            "cost": self.cost,
            "group": self.group,
        })

    @property
    def review_path_fingerprint(self):
        return self.path_fingerprint

    @property
    def fingerprint(self):
        return fingerprint({
            "status": self.status,
            "question": self.question,
            "cost": self.cost,
            "group": self.group,
            "history": self.history,
            "path": self.path_fingerprint,
        })


@dataclass(frozen=True)
class ConditionReviewLink(Exportable):
    """Bind a calibrated condition candidate to one quoted review offer.

    ``offer`` is the stable position returned by :meth:`ReviewBatch.prepare`.
    ``question`` is an optional guard against attaching a candidate to a
    different question after a batch has been rebuilt.  The candidate's own
    condition cost is metadata for the condition planner.  The quoted offer
    cost remains the only cost charged by a review plan.
    """

    offer: int
    candidate: ConditionCandidate
    question: str | None = None
    candidate_fingerprint: str | None = field(default=None, repr=False, compare=False,
                                              metadata={"optional": True})
    batch_fingerprint: str | None = field(default=None, repr=False, compare=False,
                                          metadata={"optional": True})
    path_fingerprint: str | None = field(default=None, repr=False, compare=False,
                                         metadata={"optional": True})
    source_scope: str | None = field(default=None, repr=False, compare=False,
                                     metadata={"optional": True})

    def __post_init__(self):
        if type(self.offer) is not int or self.offer < 0:
            raise ValueError("offer must be a non-negative integer")
        if not isinstance(self.candidate, ConditionCandidate):
            raise TypeError("candidate must be a ConditionCandidate")
        if self.question is not None and (not isinstance(self.question, str)
                                          or not self.question.strip()):
            raise ValueError("question must be a non-empty string when supplied")
        expected = self.candidate.fingerprint
        if self.candidate_fingerprint is None:
            object.__setattr__(self, "candidate_fingerprint", expected)
        elif self.candidate_fingerprint != expected:
            raise ValueError("candidate fingerprint does not match candidate")
        if self.source_scope is not None and self.candidate.source_scope is not None \
                and self.source_scope != self.candidate.source_scope:
            raise ValueError("candidate source scope does not match link source scope")


@dataclass(frozen=True)
class ReviewRun(Exportable):
    checks: Mapping[int, Challenge]
    stale: tuple[int, ...]
    spent: int  # actual read cost
    condition_spent: int = 0  # actual condition-computation cost


@dataclass(frozen=True)
class ReviewPlan(Exportable):
    read_budget: int
    condition_budget: int
    objective: str
    reward: int
    false_cost: int
    read_cost: int
    estimated_cost: int  # estimated read cost
    estimated_condition_cost: int
    selected: tuple[int, ...]
    reasons: tuple[str, ...]
    _jobs: tuple = _private()
    _condition_costs: tuple = _private()  # costs of the selected condition candidates
    condition_selected: tuple[str, ...] = ()
    _batch_fingerprint: str | None = field(default=None, repr=False, compare=False,
                                           metadata={"private": True})
    fallback_reason: str | None = field(default=None, metadata={"optional": True})
    strategy: str | None = field(default=None, metadata={"optional": True})
    fallback: bool = field(default=False, metadata={"optional": True})

    def execute(self):
        """Only a still-current, unused investigation can redeem a reservation."""
        checks, stale, spent = {}, [], 0
        for i, session, pending, quote, limits, scope in self._jobs:
            check = session._check(limits, scope, pending, quote)
            if check is None:
                stale.append(i)
                continue
            checks[i] = check
            spent += check.spent
        return ReviewRun(frozen(checks), tuple(stale), spent, sum(self._condition_costs))


class _LinkValidationError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _allocate(items, budget, search_limit):
    """Exact integral allocation. Each choice is (input index, cost, positive value)."""
    if not items or not budget:
        return ()
    if len({cost for _, cost, _ in items}) == 1:
        ranked = sorted(items, key=lambda item: -item[2])
        return tuple(i for i, _, _ in ranked[:budget//items[0][1]])
    if sum(cost for _, cost, _ in items) <= budget:
        return tuple(i for i, _, _ in items)
    # At a fixed cost, keep only the most valuable prefix. Never reuse an item.
    states = {0: (Fraction(0), ())}
    work = 0
    for i, cost, value in items:
        work += len(states)
        if work > search_limit:
            return None
        for paid, (score, indices) in tuple(states.items()):
            total = paid + cost
            if total > budget:
                continue
            candidate = (score + value, indices + (i,))
            old = states.get(total)
            if old is None or (-candidate[0], candidate[1]) < (-old[0], old[1]):
                states[total] = candidate
    best = min(states, key=lambda cost: (-states[cost][0], cost))
    return states[best][1]


@dataclass(frozen=True)
class ReviewBatch(Exportable):
    offers: tuple[ReviewOffer, ...]
    _tickets: tuple = _private()
    _limits: Limits = _private()
    _scope: str = _private()
    _source_scope: str | None = field(default=None, repr=False, compare=False,
                                      metadata={"private": True})

    @property
    def source_scope(self):
        return self._source_scope or fingerprint({
            "offers": tuple(offer.fingerprint for offer in self.offers),
            "scope": self._scope,
        })

    @property
    def fingerprint(self):
        return fingerprint({
            "source_scope": self.source_scope,
            "scope": self._scope,
            "limits": self._limits,
            "offers": tuple(offer.fingerprint for offer in self.offers),
        })

    @property
    def batch_fingerprint(self):
        return self.fingerprint

    def link(self, offer, candidate, *, question=None):
        """Bind a condition candidate to this batch and its exact review path."""
        if type(offer) is not int or offer < 0 or offer >= len(self.offers):
            raise ValueError("offer must point inside this review batch")
        if not isinstance(candidate, ConditionCandidate):
            raise TypeError("candidate must be a ConditionCandidate")
        if candidate.source_scope is None:
            candidate = replace(candidate, source_scope=self.source_scope)
        elif candidate.source_scope != self.source_scope:
            raise ValueError("candidate source scope does not match this review batch")
        if question is None:
            question = self.offers[offer].question
        return ConditionReviewLink(
            offer, candidate, question,
            candidate_fingerprint=candidate.fingerprint,
            batch_fingerprint=self.fingerprint,
            path_fingerprint=self.offers[offer].path_fingerprint,
            source_scope=self.source_scope,
        )

    def plan(self, read_budget, *, objective="detected", reward=1, false_cost=0, read_cost=0):
        """Compare expected benefits on the same scale as false alarms and read costs."""
        if objective not in ("detected", "errors"):
            raise ValueError("请指定 detected 或 errors")
        if (any(type(n) is not int or n < 0 for n in (read_budget, reward, false_cost, read_cost))
                or reward == 0):
            raise ValueError("预算和代价需要非负整数，收益须为正整数")
        reasons = [o.status for o in self.offers]
        free, choices = [], []
        for i, o in enumerate(self.offers):
            if o.status == "cached":
                free.append(i)
            if o.status != "ready":
                continue
            h = o.history
            hits = h.detected if objective == "detected" else h.errors
            benefit = Fraction(reward*hits - false_cost*h.false_alarms, h.assessed) - read_cost*o.cost
            if benefit <= 0:
                reasons[i] = "no_gain"
            elif o.cost > read_budget:
                reasons[i] = "deferred"
            else:
                choices.append((i, o.cost, benefit))
        paid = _allocate(choices, read_budget, self._limits.search_limit)
        for i, _, _ in choices:
            reasons[i] = "search_limit" if paid is None else "deferred"
        selected = tuple(free) + (paid or ())
        for i in selected:
            reasons[i] = "selected"
        jobs = tuple((i, *self._tickets[i], self._limits, self._scope) for i in selected)
        plan = ReviewPlan(read_budget, 0, objective, reward, false_cost, read_cost,
                          sum(self.offers[i].cost for i in selected), 0,
                          selected, tuple(reasons), jobs, (), ())
        return replace(plan, _batch_fingerprint=self.fingerprint)

    def plan_conditions(self, condition_budget, read_budget, links, *, search_limit=None,
                        fallback=True, fallback_plan=None):
        """Rank review offers with two independent budgets.

        ``condition_budget`` bounds which condition candidates are activated
        (each candidate spends its own ``cost``); ``read_budget`` bounds which
        quoted offers are read.  The two budgets never offset each other: a
        surplus of one cannot pay for the other.  Only links whose candidate
        is activated may use condition values for ranking; other offers keep
        their ordinary status.  This method never reads a session or changes
        an answer.  Invalid links and an incomplete exact allocation fall back
        to the ordinary detected-review plan by default.
        """
        if type(fallback) is not bool:
            raise TypeError("fallback must be a boolean")
        for label, value in (("condition_budget", condition_budget), ("read_budget", read_budget)):
            if type(value) is not int or value < 0:
                raise ValueError(f"{label} must be a non-negative integer")
        baseline = self._baseline(read_budget, fallback_plan)
        if search_limit is None:
            search_limit = self._limits.search_limit
        if type(search_limit) is not int or search_limit < 1:
            raise ValueError("search_limit must be a positive integer")
        try:
            links = tuple(links)
            if not links:
                return baseline if fallback else self._condition_plan(
                    condition_budget, read_budget, (), search_limit)
            if any(not isinstance(link, ConditionReviewLink) for link in links):
                raise _LinkValidationError("invalid_link", "links must contain ConditionReviewLink values")
            offers = set()
            candidates = set()
            for link in links:
                if link.offer >= len(self.offers):
                    raise _LinkValidationError("offer_missing",
                                               "condition link points outside this review batch")
                if link.offer in offers:
                    raise _LinkValidationError("duplicate_offer",
                                               "a review offer can have only one condition link")
                if link.candidate.key in candidates:
                    raise _LinkValidationError("duplicate_candidate",
                                               "a condition candidate can be linked only once")
                self._validate_link(link)
                if link.question is not None and link.question != self.offers[link.offer].question:
                    raise _LinkValidationError("question_changed",
                                               "condition link question does not match the review offer")
                offers.add(link.offer)
                candidates.add(link.candidate.key)
            # Condition allocation is independent of reading: candidates are
            # bought with their own cost under condition_budget only.
            from .conditions import plan_conditions as allocate_conditions
            allocation = allocate_conditions(
                tuple(link.candidate for link in links), condition_budget,
                search_limit=search_limit)
            active = set(allocation.selected)
            activated = tuple(link for link in links if link.candidate.key in active)
            plan = self._condition_plan(
                condition_budget, read_budget, activated, search_limit, baseline, fallback)
            condition_costs = tuple(
                link.candidate.cost for link in activated if link.candidate.key in active)
            return replace(
                plan, condition_selected=allocation.selected,
                estimated_condition_cost=sum(condition_costs), _condition_costs=condition_costs)
        except (TypeError, ValueError) as error:
            if fallback:
                reason = getattr(error, "code", "invalid_condition_mapping")
                return replace(baseline, fallback_reason=reason, strategy="review", fallback=True)
            raise

    def _baseline(self, read_budget, fallback_plan):
        if fallback_plan is None:
            return self.plan(read_budget)
        if not isinstance(fallback_plan, ReviewPlan):
            raise TypeError("fallback_plan must be a ReviewPlan")
        if fallback_plan.read_budget != read_budget:
            raise ValueError("fallback_plan budget does not match requested budget")
        if fallback_plan._batch_fingerprint != self.fingerprint:
            raise ValueError("fallback_plan belongs to another review batch")
        return fallback_plan

    def _validate_link(self, link):
        if link.candidate_fingerprint != link.candidate.fingerprint:
            raise _LinkValidationError("candidate_changed", "condition candidate fingerprint changed")
        if link.batch_fingerprint is not None and link.batch_fingerprint != self.fingerprint:
            raise _LinkValidationError("batch_changed", "condition link belongs to another review batch")
        if link.path_fingerprint is not None \
                and link.path_fingerprint != self.offers[link.offer].path_fingerprint:
            raise _LinkValidationError("path_changed", "condition link review path changed")
        if link.source_scope is not None and link.source_scope != self.source_scope:
            raise _LinkValidationError("source_changed", "condition link source scope changed")

    def _condition_plan(self, condition_budget, read_budget, links, search_limit,
                        baseline=None, fallback=True):
        """Build the condition-ranked plan after structural link checks."""
        if baseline is None:
            baseline = self.plan(read_budget)
        reasons = [offer.status for offer in self.offers]
        free = [i for i, offer in enumerate(self.offers) if offer.status == "cached"]
        choices = []
        linked = {link.offer for link in links}
        for i, offer in enumerate(self.offers):
            if i not in linked and offer.status == "ready":
                reasons[i] = "unlinked"
        for link in links:
            i, candidate = link.offer, link.candidate
            offer = self.offers[i]
            if offer.status == "cached":
                continue
            if offer.status != "ready":
                continue
            if candidate.status not in ("ready", "validated"):
                reasons[i] = candidate.status
                continue
            if candidate.value <= 0:
                reasons[i] = "no_gain"
                continue
            if type(offer.cost) is not int or offer.cost < 0:
                raise ValueError("a ready review offer must have a non-negative integer cost")
            if offer.cost == 0:
                free.append(i)
            elif offer.cost > read_budget:
                reasons[i] = "deferred"
            else:
                choices.append((i, offer.cost, Fraction(str(candidate.value))))
        paid = _allocate(choices, read_budget, search_limit)
        if paid is None:
            if fallback:
                return replace(baseline, fallback_reason="condition_search_limit",
                               strategy="review", fallback=True)
            for i, _, _ in choices:
                reasons[i] = "search_limit"
            selected = tuple(free)
            return self._finish_condition_plan(condition_budget, read_budget, selected, reasons)
        for i, _, _ in choices:
            reasons[i] = "deferred"
        selected = tuple(free) + tuple(paid)
        return self._finish_condition_plan(condition_budget, read_budget, selected, reasons)

    def _finish_condition_plan(self, condition_budget, read_budget, selected, reasons):
        selected = tuple(dict.fromkeys(selected))
        for i in selected:
            reasons[i] = "selected"
        jobs = tuple((i, *self._tickets[i], self._limits, self._scope) for i in selected)
        plan = ReviewPlan(read_budget, condition_budget, "conditions", 1, 0, 0,
                          sum(self.offers[i].cost for i in selected), 0,
                          selected, tuple(reasons), jobs, (), (),
                          strategy="conditions")
        return replace(plan, _batch_fingerprint=self.fingerprint)


def _key(report, check):
    # Never key on a subject, future reading, or label of the current object.
    path = tuple((s.projection, s.response) for s in report.steps)
    step = check.step
    return (report.trigger, path, report.majority, check.scope, step.projection, step.requested, step.estimated_cost)


def _validate(reference, rows):
    keys = tuple(reference.schema.fields)
    ids = set(reference._ids)
    vectors = {tuple(r.fields[k] for k in keys) for r in reference.records}
    for r in rows:
        if not isinstance(r, Record) or r.fields.keys() != reference.schema.fields.keys():
            raise ValueError("校准记录与登记字段不符")
        name(r.label)
        vector = tuple(r.fields[k] for k in keys)
        if name(r.uid) in ids or vector in vectors:
            raise ValueError("参考和校准记录的编号与输入向量必须分开，校准样本不可重复")
        ids.add(r.uid)
        vectors.add(vector)
    return frozenset(ids)


@dataclass(frozen=True)
class ReviewPolicy(Exportable):
    """A policy is specific to an application and its fixed reference table."""
    calibration_size: int
    assessed: int
    scope: str
    _app: object = _private()
    _reference: Contrast = _private()
    _ids: frozenset = _private()
    _groups: Mapping = _private()
    _limits: Limits = _private()
    _models: Mapping | None = _private()

    @property
    def source_scope(self):
        schema = self._reference.schema
        return fingerprint({
            "app_version": getattr(self._app, "version", None),
            "schema": {
                "goal": schema.goal,
                "evidence": schema.evidence,
                "fields": schema.fields,
                "links": schema.links,
            },
            "reference_ids": tuple(sorted(self._reference._ids)),
            "calibration_ids": tuple(sorted(self._ids)),
            "support": self._reference.support,
            "scope": self.scope,
        })

    @classmethod
    def fit(cls, app, reference, calibration, *, initial=Limits(rounds=3, read_budget=3),
            review=Limits(read_budget=1), scope="without_one", reproject=False, max_order=2):
        if not isinstance(reference, Contrast) or not all(isinstance(x, Limits) for x in (initial, review)):
            raise TypeError("需要 Contrast 和两份 Limits")
        if scope not in ("without_one", "auto"):
            raise ValueError("预算复查范围应为 without_one 或 auto")
        if type(reproject) is not bool:
            raise TypeError("reproject 需要布尔值")
        if type(max_order) is not int or max_order < 2 or (max_order > 2 and not reproject):
            raise ValueError("max_order 至少为 2，高阶投影需开启 reproject")
        rows = tuple(calibration)
        ids = _validate(reference, rows)
        groups, assessed = {}, 0
        fit = InteractionFit() if reproject else None
        for row in rows:
            def read(task, axis):
                v = row.fields.get(axis.key)
                return Observation("unknown") if v is None else Observation("known", v, "calibration")

            session = app.session(reader=read)
            task = Task(row.uid, (reference.schema.goal,))
            session.ask(task, limits=Limits(read_budget=0))
            report = session.investigate(reference, limits=initial)
            if scope != "auto" and report.status != "reference_agreement":
                continue
            if fit is not None:
                fit.observe(session, app, reference, scope, row)
            check = session.challenge(limits=review, scope=scope)
            if fit is not None and check.warning is False:
                fit.observe(session, app, reference, scope, row)
            if check.warning is None or not check.spent:
                continue
            key = _key(report, check)
            error = report.majority != row.label
            for bucket in (key, (key, check.outside_span)):
                groups[bucket] = groups.get(bucket, ReviewHistory()).add(error, check.warning)
            assessed += 1
        models = fit.finish(reference.support, review.search_limit, max_order) if fit is not None else None
        return cls(len(rows), assessed, scope, app, reference, ids, frozen(groups), review, models)

    def reproject(self, session):
        """Score a current path with frozen calibration tables. Never amend a vote or plan."""
        if not isinstance(session, InquirySession):
            raise TypeError("需要 InquirySession")
        if self._models is None:
            return InteractionReport("disabled")
        subject, view, status = session._projection_view(self._app, self._reference, self.scope)
        if subject in self._ids:
            raise ValueError("不能把参与校准或参考的对象作为检验对象")
        if status is not None:
            return InteractionReport(status)
        model = self._models.get(view.key)
        if model is None:
            return InteractionReport("unseen_path", view.key.phase)
        return model.predict(view)

    def _offer(self, pending, check, status):
        path_fingerprint = None
        if check is not None and check.step is not None:
            path_fingerprint = fingerprint({"scope": self.scope, "path": _key(pending[1], check)})
        if check is None or check.step is None:
            return ReviewOffer(status, _path_fingerprint=path_fingerprint)
        step = check.step
        if not step.estimated_cost:
            return ReviewOffer("cached", step.question, 0, _path_fingerprint=path_fingerprint)
        key = _key(pending[1], check)
        group = self._groups.get((key, check.outside_span), ReviewHistory())
        level = "span"
        if group.assessed < self._reference.support:
            group = self._groups.get(key, ReviewHistory())
            level = "path"
        state = "ready" if group.assessed >= self._reference.support else "insufficient_support"
        return ReviewOffer(state, step.question, step.estimated_cost, level, group,
                           path_fingerprint)

    def prepare(self, sessions):
        """Quote the possible reviews in input order. Do not read facts or invoke a reader."""
        offers, tickets, seen = [], [], set()
        for session in sessions:
            if not isinstance(session, InquirySession):
                raise TypeError("需要 InquirySession")
            subject, pending, check, status = session._preview(self._app, self._reference, self._limits, self.scope)
            if subject is not None:
                if subject in self._ids or subject in seen:
                    raise ValueError("复查对象不得重复或参与参考及校准")
                seen.add(subject)
            offers.append(self._offer(pending, check, status))
            tickets.append((session, pending, check))
        return ReviewBatch(tuple(offers), tuple(tickets), self._limits, self.scope,
                           self.source_scope)
