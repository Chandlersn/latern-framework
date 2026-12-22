"""Planning cannot see future readings. The scarce resource is shared across sessions."""

from dataclasses import replace
from fractions import Fraction
from itertools import combinations, product
import json
import re
from unittest import TestCase
from unittest.mock import Mock

from lantern import ConditionReviewLink, Contrast, Limits, Record, ReviewPolicy, Task
from lantern.studies.budget_study import example, paired_trial, split
from lantern.studies.feedback_study import domain
from lantern.framework import Observation
from lantern.framework.evaluation.budget import _allocate
from lantern.framework.evaluation.conditions import ConditionCandidate
from lantern.tests.support import table


ONE = Limits(read_budget=1, rounds=1)


def measure(value):
    return Observation("known", value, "private-source", "private-quote")


class BudgetTests(TestCase):
    def setUp(self):
        self.app, self.ref, self.rows = example()
        self.policy = ReviewPolicy.fit(self.app, self.ref, self.rows)
        self.calls = []

    def start(self, uid, first=1, extra=.23):
        def read(task, axis):
            self.calls.append((uid, axis.key))
            if axis.key == "a":
                return measure(first)
            return extra if isinstance(extra, Observation) else measure(extra)

        s = self.app.session(reader=read)
        initial = s.ask(Task(uid, ("group",)))
        self.assertFalse(initial.result.answers)
        self.assertEqual(s.investigate(self.ref).status, "reference_agreement")
        return s

    def test_first_choose_whose_error_can_be_exposed_then_pay_for_one_read(self):
        sessions = self.start("private-A", 0), self.start("private-B", 1)
        batch = self.policy.prepare(sessions)
        self.assertEqual(batch.offers[0].history.errors, 3)
        self.assertEqual(batch.offers[0].history.detected, 0)
        self.assertEqual(batch.offers[1].history.detected, 2)
        baseline = batch.plan(1, objective="errors")
        plan = batch.plan(1)
        self.assertEqual((baseline.selected, plan.selected), ((0,), (1,)))
        self.assertEqual(plan.reasons, ("no_gain", "selected"))
        self.assertEqual(self.calls, [("private-A", "a"), ("private-B", "a")])
        self.assertEqual(batch.plan(0).estimated_cost, 0)
        result = plan.execute()
        self.assertEqual(self.calls[-1], ("private-B", "b"))
        self.assertEqual((len(self.calls), result.spent, result.checks[1].warning), (3, 1, True))
        self.assertEqual(sessions[1].distill().status, "empty")
        for obj in (self.policy, batch, plan, result):
            self.assertNotIn("private", json.dumps(obj.to_dict()))

    def test_readers_and_facts_cannot_influence_a_quote(self):
        left, right = self.start("left", extra=.3), self.start("right", extra=.9)
        facts = self.app.session({"a": 1, "b": .9624})
        facts.ask(Task("sheet", ("group",)))
        facts.investigate(self.ref)
        batch = self.policy.prepare([left, right, facts])
        self.assertEqual(len(set(batch.offers)), 1)
        self.assertEqual(batch.plan(2).selected, (0, 1))
        self.assertNotIn("9624", json.dumps(batch.to_dict()))
        result = batch.plan(2).execute()
        self.assertTrue(result.checks[0].warning)
        self.assertFalse(result.checks[1].warning)
        self.assertEqual(result.spent, 2)

    def test_two_plans_cannot_spend_twice_on_one_investigation(self):
        s = self.start("u")
        batch = self.policy.prepare([s])
        p, q = batch.plan(1), batch.plan(2)
        self.assertEqual(p.execute().spent, 1)
        self.assertEqual(q.execute().stale, (0,))
        self.assertEqual(p.execute().spent, 0)
        self.assertEqual(self.policy.prepare([s]).offers[0].status, "already_reviewed")
        self.assertEqual(len(self.calls), 2)

    def test_a_new_investigation_or_formal_task_revokes_the_ticket(self):
        a, b, c = [self.start(i) for i in ("u", "v", "w")]
        plan = self.policy.prepare([a, b, c]).plan(3)
        a.ask(Task("u", ("group",)))
        b.investigate(self.ref)
        c.challenge(limits=ONE)
        run = plan.execute()
        self.assertEqual((run.spent, run.stale), (0, (0, 1, 2)))
        self.assertEqual(len(self.calls), 4)

    def test_a_changed_price_invalidates_the_quote_before_spending(self):
        s = self.start("u")
        plan = self.policy.prepare([s]).plan(1)
        self.app.axes = {**self.app.axes, "b": replace(self.app.axes["b"], cost=2)}
        self.assertEqual(plan.execute().stale, (0,))
        self.assertEqual(self.calls, [("u", "a")])

    def test_paid_and_cached_readings_are_separate(self):
        s = self.start("u")
        s.challenge(limits=ONE)
        s.investigate(self.ref)
        batch = self.policy.prepare([s])
        self.assertEqual(batch.offers[0].status, "cached")
        result = batch.plan(0).execute()
        self.assertEqual((result.spent, result.checks[0].step.reused), (0, ("b",)))
        self.assertEqual(len(self.calls), 2)

    def test_unknown_is_charged_and_not_an_endorsement(self):
        s = self.start("u", extra=Observation("unknown"))
        result = self.policy.prepare([s]).plan(1).execute()
        self.assertEqual(result.spent, 1)
        self.assertIsNone(result.checks[0].warning)

    def test_budgeted_conflict_clears_the_session(self):
        s = self.start("u", extra=Observation("conflict", source="doc"))
        run = self.policy.prepare([s]).plan(1).execute()
        self.assertEqual(run.checks[0].status, "conflict")
        self.assertFalse(s.inquiry_gaps)
        self.assertEqual(s.challenge(limits=ONE).status, "not_applicable")

    def test_sparse_groups_fall_back_only_within_the_same_path(self):
        outside = self.start("u", first=1.1)
        quote = self.policy.prepare([outside]).offers[0]
        self.assertEqual((quote.group, quote.history.assessed), ("path", 4))
        smaller = ReviewPolicy.fit(self.app, self.ref, self.rows[:-1])
        batch = smaller.prepare([outside])
        self.assertEqual(batch.offers[0].status, "insufficient_support")
        self.assertFalse(batch.plan(20).selected)
        self.assertEqual(len(self.calls), 1)

    def test_costs_can_justify_leaving_budget_unused(self):
        batch = self.policy.prepare([self.start("one"), self.start("two", 0)])
        self.assertEqual(batch.plan(2, reward=2, read_cost=1).selected, ())
        self.assertEqual(batch.plan(2, reward=3, read_cost=1).selected, (0,))
        self.assertEqual(batch.plan(2, objective="errors", false_cost=3).selected, (0,))
        for args in (dict(read_budget=-1), dict(read_budget=True),
                     dict(read_budget=1, false_cost=-1),
                     dict(read_budget=0, reward=0), dict(read_budget=1, objective="truth")):
            with self.assertRaises(ValueError):
                batch.plan(**args)

    def test_two_budgets_do_not_offset_each_other(self):
        sessions = self.start("dual-A", 0), self.start("dual-B", 1)
        batch = self.policy.prepare(sessions)
        links = (
            batch.link(0, ConditionCandidate("high", 99, 3., "ready", "sign", (1,), 1.)),
            batch.link(1, ConditionCandidate("low", 1, 2., "ready", "sign", (1,), 1.)),
        )
        # Generous read budget cannot pay for an unaffordable condition.
        poor_condition = batch.plan_conditions(0, 100, links)
        self.assertEqual((poor_condition.condition_selected, poor_condition.selected), ((), ()))
        # Generous condition budget cannot pay for an unaffordable read.
        poor_read = batch.plan_conditions(100, 0, links)
        self.assertEqual((poor_read.condition_selected, poor_read.selected),
                         (("high", "low"), ()))
        # Raising only the condition budget leaves the read budget untouched.
        raised = batch.plan_conditions(100, 1, links)
        self.assertEqual(raised.read_budget, 1)
        self.assertEqual(raised.estimated_cost, 1)

    def test_condition_links_only_change_offer_ranking(self):
        sessions = self.start("condition-A", 0), self.start("condition-B", 1)
        batch = self.policy.prepare(sessions)
        baseline = batch.plan(1)
        links = (
            batch.link(0, ConditionCandidate("high", 99, 3., "ready", "sign", (1,), 1.)),
            batch.link(1, ConditionCandidate("low", 1, 2., "ready", "sign", (1,), 1.)),
        )
        # With enough condition budget both candidates are activated and the
        # higher calibrated value wins the single read slot.
        plan = batch.plan_conditions(100, 1, links)
        self.assertEqual(baseline.selected, (1,))
        self.assertEqual((plan.objective, plan.selected, plan.estimated_cost,
                          plan.strategy, plan.fallback),
                         ("conditions", (0,), 1, "conditions", False))
        self.assertEqual(plan.condition_selected, ("high", "low"))
        self.assertEqual(plan.estimated_condition_cost, 100)
        self.assertEqual(self.calls, [("condition-A", "a"), ("condition-B", "a")])
        run = plan.execute()
        self.assertEqual((run.spent, run.condition_spent, self.calls[-1]),
                         (1, 100, ("condition-A", "b")))

    def test_condition_mapping_failure_falls_back_or_can_be_strict(self):
        batch = self.policy.prepare([self.start("condition-C", 0), self.start("condition-D", 1)])
        candidate = ConditionCandidate("guard", 1, 2., "ready", "sign", (1,), 1.)
        bad = (ConditionReviewLink(0, candidate, question="a different question"),)
        fallback = batch.plan_conditions(1, 1, bad)
        self.assertEqual((fallback.selected, fallback.reasons, fallback.fallback_reason,
                          fallback.strategy, fallback.fallback),
                         (batch.plan(1).selected, batch.plan(1).reasons,
                          "question_changed", "review", True))
        self.assertEqual((fallback.to_dict()["strategy"], fallback.to_dict()["fallback"],
                          fallback.to_dict()["fallback_reason"]),
                         ("review", True, "question_changed"))
        with self.assertRaises(ValueError):
            batch.plan_conditions(1, 1, bad, fallback=False)

    def test_condition_search_limit_falls_back_without_partial_selection(self):
        batch = self.policy.prepare([self.start("condition-E", 0), self.start("condition-F", 1)])
        offers = (replace(batch.offers[0], cost=1), replace(batch.offers[1], cost=2))
        batch = replace(batch, offers=offers)
        links = (
            batch.link(0, ConditionCandidate("first", 1, 5., "ready", "sign", (1,), 1.)),
            batch.link(1, ConditionCandidate("second", 1, 4., "ready", "sign", (1,), 1.)),
        )
        # The search limit applies to the condition allocation. An incomplete
        # condition search activates no candidate, so no offer gets a condition
        # ranking; it must not silently fall through to a partial selection.
        limited = batch.plan_conditions(2, 2, links, search_limit=1)
        self.assertEqual((limited.selected, limited.condition_selected,
                          limited.strategy, limited.fallback), ((), (), "conditions", False))
        strict = batch.plan_conditions(2, 2, links, search_limit=1, fallback=False)
        self.assertEqual((strict.selected, strict.condition_selected), ((), ()))

    def test_bound_condition_links_carry_batch_path_and_source_identities(self):
        batch = self.policy.prepare([self.start("bound-A", 0), self.start("bound-B", 1)])
        ordinary = batch.plan(1)
        self.assertNotIn("strategy", ordinary.to_dict())
        self.assertNotIn("fallback", ordinary.to_dict())
        self.assertNotIn("fallback_reason", ordinary.to_dict())
        candidate = ConditionCandidate("bound", 1, 2., "ready", "sign", (1,), 1.)
        link = batch.link(0, candidate)
        self.assertEqual(link.question, batch.offers[0].question)
        self.assertEqual(link.candidate.source_scope, batch.source_scope)
        self.assertEqual(link.candidate_fingerprint, link.candidate.fingerprint)
        self.assertEqual(link.batch_fingerprint, batch.fingerprint)
        self.assertEqual(link.path_fingerprint, batch.offers[0].path_fingerprint)
        self.assertTrue({"candidate_fingerprint", "batch_fingerprint",
                         "path_fingerprint", "source_scope"}.issubset(link.to_dict()))
        self.assertEqual(batch.plan_conditions(1, 1, (link,)).selected, (0,))

    def test_a_bound_link_from_another_batch_falls_back_with_a_public_reason(self):
        batch = self.policy.prepare([self.start("bound-C", 0), self.start("bound-D", 1)])
        candidate = ConditionCandidate("bound", 1, 2., "ready", "sign", (1,), 1.)
        link = batch.link(0, candidate)
        changed = replace(batch, offers=(replace(batch.offers[0], question="changed"),
                                         batch.offers[1]))
        fallback = changed.plan_conditions(1, 1, (link,))
        self.assertEqual(fallback.fallback_reason, "batch_changed")
        with self.assertRaises(ValueError):
            changed.plan_conditions(1, 1, (link,), fallback=False)

    def test_original_review_plan_can_be_reused_as_the_fallback_baseline(self):
        batch = self.policy.prepare([self.start("bound-E", 0), self.start("bound-F", 1)])
        baseline = batch.plan(1, objective="errors")
        bad = (ConditionReviewLink(0, ConditionCandidate("guard", 1, 2., "ready", "sign", (1,), 1.),
                                   question="changed"),)
        fallback = batch.plan_conditions(1, 1, bad, fallback_plan=baseline)
        self.assertEqual((fallback.objective, fallback.selected, fallback.fallback_reason),
                         ("errors", baseline.selected, "question_changed"))
        other = self.policy.prepare([self.start("bound-G", 0)]).plan(1)
        with self.assertRaises(ValueError):
            batch.plan_conditions(1, 1, bad, fallback_plan=other)

    def test_reference_calibration_and_subjects_cannot_be_interchanged(self):
        r = self.rows[0]
        for bad in (replace(r, uid="train0"), replace(r, fields=self.ref.records[0].fields),
                    replace(r, fields={"a": 0}), replace(r, uid="repeat", fields=self.rows[1].fields)):
            with self.assertRaises(ValueError):
                ReviewPolicy.fit(self.app, self.ref, [bad, self.rows[1]])
        with self.assertRaises(ValueError):
            self.policy.prepare([self.start("prior0")])
        with self.assertRaises(ValueError):
            self.policy.prepare([self.start("x"), self.start("x")])
        s = self.start("obj")
        s.investigate(Contrast(self.ref.schema, self.ref.records))
        with self.assertRaises(ValueError):
            self.policy.prepare([s])
        other = domain(self.ref.schema).session()
        with self.assertRaises(ValueError):
            self.policy.prepare([other])


class DividedTests(TestCase):
    def setUp(self):
        self.schema = table("ab")
        self.app = domain(self.schema)
        # a creates a 12:4 majority. b is balanced in the full table but
        # challenges that majority within a=0, without relaxing any predicate.
        groups = ((0, 0, "A"*10), (0, 1, "AABBBB"), (1, 0, "B"*10), (1, 1, "AAAABB"))
        values = [(a, b, label) for a, b, labels in groups for label in labels]
        self.ref = Contrast(self.schema, [
            Record(str(i), dict(a=a, b=b), label) for i, (a, b, label) in enumerate(values)])

    def sample(self, reference, limits=ONE):
        s = self.app.session({"a": 0, "b": 1})
        s.ask(Task("sample", ("x",)))
        report = s.investigate(reference, limits=limits)
        return s, report

    def test_keep_every_prior_answer_while_rivals_are_still_present(self):
        session, vote = self.sample(self.ref)
        self.assertEqual(vote.votes, {"A": 12, "B": 4})
        self.assertEqual(session.challenge(limits=ONE).status, "not_applicable")
        check = session.challenge(scope="auto", limits=ONE)
        self.assertEqual((check.scope, check.status), ("remaining", "opposed"))
        self.assertFalse(check.pivot or check.without)
        self.assertEqual(check.exclusions[0].kept, vote.votes)
        self.assertEqual(check.step.predictions["是"], {"A": 10})
        self.assertEqual(check.votes, {"A": 2, "B": 4})
        self.assertEqual(check.step.requested, ("b",))

    def test_no_majority_never_counts_as_a_new_warning(self):
        for labels in ("AAAABBBB", "AAABBBCC", "AAAAABBB"):
            rows = [Record(str(i), dict(a=i//8, b=1), label)
                    for i, label in enumerate(labels + "C"*8)]
            session, vote = self.sample(Contrast(self.schema, rows))
            self.assertEqual(vote.status, "round_limit")
            check = session.challenge(scope="auto", limits=ONE)
            self.assertEqual(check.status, "no_contrast" if labels.count("A") > 4 else "no_majority")
            self.assertIsNone(check.warning)
            self.assertEqual(check.spent, 0)

    def test_zero_initial_readings_do_not_invent_an_evidenced_vote(self):
        ref = Contrast(self.schema, self.ref.records[:23])
        s, vote = self.sample(ref, limits=Limits(read_budget=0))
        self.assertEqual(vote.votes, {"A": 12, "B": 11})
        self.assertEqual(vote.status, "read_limit")
        self.assertEqual(s.challenge(limits=ONE, scope="auto").status, "no_observation")

    def test_fit_and_execute_a_divided_path(self):
        rows = [Record(f"fit{i}", dict(a=0, b=0.6+i/10), "B") for i in range(4)]
        s, _ = self.sample(self.ref)
        old = ReviewPolicy.fit(self.app, self.ref, rows, initial=ONE)
        self.assertEqual(old.assessed, 0)
        self.assertEqual(old.prepare([s]).offers[0].status, "not_applicable")
        policy = ReviewPolicy.fit(self.app, self.ref, rows, initial=ONE, scope="auto")
        self.assertEqual(policy.assessed, 4)
        plan = policy.prepare([s]).plan(1)
        self.assertEqual(plan.selected, (0,))
        self.assertEqual(plan.execute().checks[0].status, "opposed")


class AllocationTests(TestCase):
    def test_mixed_prices_against_exhaustive_search(self):
        values = (Fraction(3, 5), Fraction(1, 2), Fraction(1, 2), Fraction(1, 7))
        for costs in product((1, 2, 3), repeat=4):
            items = list(zip(range(4), costs, values))
            def value(indices):
                cost = sum(costs[i] for i in indices)
                return sum(values[i] for i in indices), -cost
            subsets = [c for n in range(5) for c in combinations(range(4), n)]
            for budget in range(9):
                chosen = _allocate(items, budget, 1000)
                self.assertEqual(len(set(chosen)), len(chosen))
                optimum = max(value(c) for c in subsets if -value(c)[1] <= budget)
                self.assertEqual(value(chosen), optimum)

    def test_limited_search_never_claims_a_greedy_choice_is_optimal(self):
        items = [(0, 3, 5), (1, 2, 3), (2, 2, 3)]
        self.assertIsNone(_allocate(items, 4, 1))
        self.assertEqual(_allocate(items, 4, 100), (1, 2))
        self.assertEqual(_allocate([], 0, 1), ())

    def test_dataset_inputs_and_identifiers_are_disjoint(self):
        for dataset, counts in (("robot", (256, 2600, 2600)), ("satellite", (256, 4179, 2000)),
                                ("banknote", (256, 546, 546))):
            schema, train, calibration, held, _ = split(dataset)
            self.assertNotIn(schema.goal, schema.fields)
            self.assertEqual(tuple(map(len, (train, calibration, held))), counts)
            rows = train + calibration + held
            self.assertEqual(len({r.uid for r in rows}), len(rows))
            self.assertEqual(len({tuple(r.fields.values()) for r in rows}), len(rows))

    def test_model_receives_exactly_the_selected_readings(self):
        def extract(req):
            (source, text), = req["documents"].items()
            self.assertNotIn("group", text)
            value, = re.findall(r"记录值为 (.*?)。", text)
            return dict(axis=req["axis"], status="known", source=source, quote=text, value=value)

        client = Mock(side_effect=extract, last_total_tokens=1)
        trial = paired_trial(client)
        self.assertEqual(trial.pop("tokens"), [1, 1, 1])
        self.assertEqual(trial, {k: v for k, v in paired_trial().items() if k != "tokens"})
        self.assertEqual(trial["calls"], [("合成甲", "a"), ("合成乙", "a"), ("合成乙", "b")])
