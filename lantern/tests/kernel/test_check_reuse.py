"""A reusable calculation must never create or replace an independent witness."""

from dataclasses import replace
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from lantern.studies.agnes_experiment import SUBJECT, _split_domain, minimal_questions
from lantern.framework import Limits, Task
from lantern.framework import retention
from lantern.framework.engine import _Execution, _TrialChecks
from lantern.tests.support import bind
from lantern.tests.support import engine, rule, task
from lantern.tests.support import op, slot, supplied
from lantern.tests.support import domain


def alias_domain(method):
    return domain({"a": slot("raw")}, [method], {g: slot("answer") for g in "xy"})


def reviews(result):
    return [r for cycle in result.cycles for r in cycle.reviews]


class LocalChecks(TestCase):
    def test_reuse_is_an_explicit_boolean_promise_on_typed_operations(self):
        method = op("calc", ("raw",), "answer")
        with self.assertRaises(TypeError):
            replace(method, pure=1)
        app = alias_domain(method)
        out = app.evolve(task("x", "y"), {"a": 2}, strategy="joint")
        self.assertEqual((out.checks, out.reused_checks), (2, 0))
        manual = engine(*(replace(rule(g, "a"), operator="calc", expression="calc(a)")
                          for g in "xy"))
        self.assertEqual(manual.evolve(task("x", "y"), {"a": 2}).reused_checks, 0)

    def test_aliases_share_evaluation_but_get_individual_reviews_and_output_names(self):
        app = alias_domain(replace(op("calc", ("raw",), "answer"), pure=True))
        out = app.evolve(task("x", "y"), {"a": 12345}, limits=Limits(checks=1))
        self.assertEqual(out.result.answers, {"x": 12345, "y": 12345})
        self.assertEqual([(r.output, r.reused) for r in reviews(out.result)],
                         [("x", False), ("y", True)])
        self.assertEqual((out.checks, out.reused_checks), (1, 1))
        self.assertEqual(out.history[0].reused_checks, 1)
        self.assertEqual(out.to_dict()["reused_checks"], 1)
        self.assertNotIn("12345", json.dumps(out.to_dict()))
        self.assertFalse(any(r.reused for r in reviews(app.run(task("x", "y"), {"a": 12345}))))

    def test_same_inputs_do_not_merge_different_operators_or_hide_conflict(self):
        a = replace(op("left", ("raw",), "answer"), pure=True)
        b = replace(a, key="right", derive=lambda v: v[0]+1, verify=lambda v, y: True)
        app = domain({"a": slot("raw")}, [a], reserve=[b])
        out = app.evolve(task("x"), {"a": 2}, strategy="minimal")
        self.assertEqual((out.stop, out.checks, out.reused_checks), ("conflict", 2, 1))
        self.assertIsNone(out.result)
        self.assertIsNone(out.comparison.selected)
        self.assertFalse(out.comparison.frontier)

    def test_same_value_and_operator_do_not_merge_separate_operands_or_sources(self):
        method = replace(op("copy", ("raw",), "answer"), pure=True)
        app = domain({"a": slot("raw"), "b": slot("raw")}, [method])
        t = replace(task("x"), confirm=("x",))
        for shared in (True, False):
            out = app.evolve(t, reader=lambda _, a: supplied(1, "file" if shared else a.key))
            self.assertEqual((out.checks, out.reused_checks), (2, 0))
            self.assertEqual(bool(out.result.answers), not shared)
            self.assertEqual(bool(out.result.audit[0].disjoint), not shared)

    def test_distinct_scalar_types_and_signed_zero_are_distinct_cache_keys(self):
        method = replace(op("copy", ("raw",), "answer"), pure=True,
                         derive=lambda v: v[0], verify=lambda v, y: True)
        app = alias_domain(method)
        # Exercise a shared search store even when an upstream value changes.
        cache = _TrialChecks(app.domain)
        for i, value in enumerate((True, 1, 1.0, 0.0, -0.0, "1", True)):
            run = _Execution(app, task("x"), {"a": value}, None, None, None, Limits(),
                             trial_checks=cache)
            result = run.run()
            self.assertEqual(repr(result.answers["x"]), repr(value))
            self.assertEqual(run.reused_checks, int(i == 6))

    def test_negative_results_are_recorded_without_promoting_an_answer(self):
        method = replace(op("bad", ("raw",), "answer"), pure=True)
        for status, change in (("inapplicable", {"applies": lambda _: False}),
                               ("insufficient", {"derive": lambda _: None}),
                               ("unverified", {"verify": lambda *_: None}),
                               ("rejected", {"verify": lambda *_: False})):
            app = alias_domain(replace(method, **change))
            out = app.evolve(task("x", "y"), {"a": 1})
            self.assertFalse(out.result.answers)
            self.assertEqual([(r.status, r.reused) for r in reviews(out.result)],
                             [(status, False), (status, True)])

    def test_prior_question_can_reuse_raw_readings_but_not_local_checks(self):
        session = alias_domain(replace(op("calc", ("raw",), "answer"), pure=True)).session({"a": 2})
        first = session.ask(task("x", "y"))
        again = session.ask(task("x", "y"), limits=Limits(read_budget=0))
        self.assertEqual((first.spent, again.spent), (1, 0))
        self.assertEqual([out.history[0].checks for out in (first, again)], [1, 1])
        self.assertFalse(reviews(again.result)[0].reused)
        self.assertEqual(session.ask(task("x", "y"), limits=Limits(checks=0)).stop, "check_limit")

    def test_cached_subsets_can_finish_after_the_last_new_check(self):
        ops = [replace(op(k, (k,), g), pure=True) for k, g in zip("uv", "xy")]
        app = domain({"a": slot("raw")}, ops, {g: slot(g) for g in "xy"})
        reader = Mock(side_effect=lambda _, a: supplied(1, a.key))
        out = app.evolve(task("x", "y"), strategy="joint", bind=bind, reader=reader,
                         limits=Limits(checks=2))
        self.assertEqual((out.checks, out.reused_checks, reader.call_count), (2, 2, 2))
        self.assertEqual([h.checks for h in out.history], [0, 2, 0, 0])
        self.assertTrue(out.comparison.optimal)
        self.assertEqual([p.score for p in out.comparison.frontier], [0, 1, 2])

    def test_exhausted_budget_does_not_start_new_reads_or_bindings(self):
        for role in ("unread", "new"):
            app = domain({"a": slot("a"), "b": slot("unread")},
                         [replace(op("old", ("a",), "answer"), pure=True)],
                         reserve=[replace(op("extra", (role,), "answer"), pure=True)])
            out = app.evolve(task("x"), {"a": 2}, strategy="minimal",
                             limits=Limits(checks=1), reader=self.fail, bind=self.fail)
            self.assertEqual(out.comparison.status, "check_limit")
            self.assertFalse(out.comparison.optimal)
            self.assertEqual((out.spent, out.checks), (1, 1))

    def test_unmarked_callbacks_execute_again_across_domains(self):
        # Baseline, alternative and independent replay of the selected baseline.
        changing = Mock(side_effect=[True, False, True])
        method = replace(op("old", ("a",), "answer"), verify=changing)
        other = replace(op("replace", ("b",), "answer"), pure=True)
        app = domain({k: slot(k) for k in "ab"}, [method], reserve=[other])
        out = app.evolve(task("x"), {"a": 1, "b": 1}, strategy="minimal")
        self.assertEqual(changing.call_count, 3)
        self.assertEqual(out.comparison.selected, 0)
        self.assertEqual(out.stop, "resolved")
        self.assertEqual(out.reused_checks, 0)


class SearchAccounting(TestCase):
    def search(self, pure, attempts, budget=256):
        app = _split_domain(True, pure=pure)
        t = Task(SUBJECT, ("books", "pages"), revision="split", confirm=("books",))
        items = dict(east=(6, "seal"), west=(5, "seal"), rows=(4, "form"),
                     receipt=(132, "desk"), total=(11, "seal"))
        with patch.object(retention, "_check_one", wraps=retention._check_one) as spy:
            out = app.evolve(t, reader=lambda _, a: supplied(*items[a.key]), bind=bind,
                             strategy="minimal", max_trials=attempts, limits=Limits(checks=budget))
        self.assertEqual(spy.call_count, out.total_checks)
        self.assertEqual(out.to_dict()["total_checks"], spy.call_count)
        return out

    def test_identical_frontier_and_witnesses_with_fewer_evaluations(self):
        for attempts in (1, 3):
            plain, fast = (self.search(pure, attempts) for pure in (False, True))
            self.assertEqual(plain.comparison, fast.comparison)
            self.assertEqual(plain.result.answers, fast.result.answers)
            self.assertEqual(plain.result.audit, fast.result.audit)
            self.assertEqual(plain.reduction.plan.axes, fast.reduction.plan.axes)
            self.assertEqual(plain.restore_checks, fast.restore_checks)
            self.assertEqual(plain.total_checks, fast.total_checks + fast.reused_checks)
            self.assertEqual(fast.reduction.plan.confirmed, ("books",))
            self.assertEqual(fast.reduction.checks, 3)
            self.assertFalse(any(r.reused for r in reviews(fast.reduction.result)))
            self.assertEqual(fast.comparison.optimal, attempts == 3)

    def test_full_search_can_finish_on_exact_budget_but_cannot_skip_final_replay(self):
        full = self.search(True, 3, 12)
        self.assertEqual((full.stop, full.checks, full.reused_checks), ("resolved", 12, 31))
        self.assertEqual([h.checks for h in full.history], [6, 3, 0, 0])
        self.assertTrue(full.comparison.optimal)
        cut = self.search(True, 3, 11)
        self.assertEqual((cut.stop, cut.checks, cut.result), ("check_limit", 11, None))
        self.assertIsNone(cut.comparison.selected)
        self.assertNotIn("accepted", [h.decision for h in cut.history])

    def test_offline_experiment_reports_candidate_and_summary_costs(self):
        rows = minimal_questions(split_rules=True)["results"]
        for name, total, restored in (("one_trial", 32, 9), ("reuse_one", 21, 9),
                                      ("all_trials", 59, 16), ("reuse_all", 28, 16)):
            row = rows[name]
            self.assertEqual((row["total_checks"], row["restore_checks"]), (total, restored))
            self.assertEqual(row["checks"] + restored, total)
            self.assertEqual(row["replay_checks"], 3)
