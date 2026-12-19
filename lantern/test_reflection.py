"""Structural discovery and adoption contracts. No external data or model."""

from dataclasses import replace
import json
from unittest import TestCase

from .framework import Axis, Lantern, Limits, ModelProposer, Observation, Task
from .test_framework import engine, rule, task
from .test_inquiry import op, slot, supplied


def domain(fields, ops, targets=None, **options):
    return Lantern.from_types([Axis(k, k) for k in fields], fields, ops,
                              targets or {"x": slot("answer")}, version="1", **options)


class DiscoveryTests(TestCase):
    def test_missing_leaf_is_proposed_with_the_whole_theoretical_chain(self):
        calls = []
        join = replace(op("join", ("left", "right"), "middle"),
                       derive=lambda vs: calls.append(vs) or sum(vs))
        app = domain({"a": slot("left"), "b": slot("right", "elsewhere")},
                     [join, op("finish", ("middle",), "answer"),
                      op("irrelevant", ("unrelated",), "other")])
        t = task("x")
        old = app.run(t, reader=self.fail)
        report = app.reflect(t, old)
        self.assertEqual(report.findings[0].reason, "missing_field")
        self.assertEqual(report.recommended, (0,))
        h, = report.hypotheses
        request, = h.requests
        self.assertEqual(request.field, slot("right"))
        self.assertEqual(h.routes[0].observations, ("a", request.key))
        self.assertEqual(h.steps[-1].inputs, (h.steps[0].output,))
        self.assertEqual(h.steps[0].field, slot("middle"))
        self.assertEqual(h.steps[-1].field, slot("answer"))
        plain = json.loads(json.dumps(report.to_dict()))
        principle = plain["hypotheses"][0]["steps"][0]["principle"]
        for key in ("condition", "prediction", "refutation", "source"):
            self.assertEqual(principle[key], getattr(join.principle, key))
        renewed = app.expand(report, version="2", axes={request.key: Axis("new", "measure", 3)})
        self.assertFalse(calls)
        self.assertNotIn("new", app.axes)
        self.assertFalse(app.rules)
        self.assertEqual(renewed.run(t, {"a": 1}).status, "needs_evidence")
        self.assertFalse(calls)
        result = renewed.run(t, {"a": 1, "new": 2})
        self.assertEqual((result.answers, result.spent), ({"x": 3}, 4))
        self.assertTrue(calls)
        with self.assertRaises(ValueError):
            renewed.run(t, memory=old.memory)

    def test_only_relevant_registered_operations_are_activated(self):
        source = {"a": slot("left"), "b": slot("right")}
        reserve = [op("join", ("left", "right"), "m"), op("final", ("m",), "answer"),
                   op("extra", ("z",), "other")]
        app = domain(source, iter(()), reserve=iter(reserve))
        source.clear()
        t = task("x")
        report = app.reflect(t)
        self.assertEqual(report.findings[0].reason, "no_operator")
        h, = report.hypotheses
        self.assertEqual((h.activate, h.requests), (("join", "final"), ()))
        new = app.expand(report, version="2")
        self.assertEqual(new.domain.reserve, (reserve[-1],))
        self.assertEqual(new.run(t, {"a": 5, "b": 3}).answers, {"x": 8})
        self.assertFalse(new.reflect(t).hypotheses)
        with self.assertRaises(ValueError):
            domain({"a": slot("left")}, reserve[:1], reserve=reserve)

    def test_repeated_roles_get_exactly_the_missing_number_of_slots(self):
        app = domain({"ask_1": slot("left")}, [op("pair", ("left",)*3, "answer")])
        report = app.reflect(task("x"))
        self.assertEqual(report.findings[0].reason, "distinct_inputs")
        h, = report.hypotheses
        self.assertEqual([q.key for q in h.requests], ["ask_2", "ask_3"])
        self.assertEqual(len(set(h.routes[0].observations)), 3)

    def test_no_unfounded_measurement_or_shortcut_around_depth(self):
        fields = {"a": slot("raw")}
        methods = [op("make", ("raw",), "m"), op("final", ("m",), "answer")]
        shallow = domain(fields, methods, depth=1)
        self.assertEqual(shallow.reflect(task("x")).findings[0].reason, "depth")
        cycle = [op("start", ("answer",), "m"), methods[1]]
        for app in (shallow, domain(fields, []), domain(fields, cycle)):
            report = app.reflect(task("x"))
            self.assertFalse(report.hypotheses)
            with self.assertRaises(ValueError):
                app.expand(report, version="2")

    def test_incomplete_joint_premises_remain_a_single_hypothesis(self):
        app = domain({"a": slot("raw")}, [op("join", ("raw", "first", "second"), "answer")])
        report = app.reflect(task("x"))
        h, = report.hypotheses
        self.assertEqual({q.field.role for q in h.requests}, {"first", "second"})
        new = app.expand(report, version="2")
        r = new.run(task("x"), {"a": 2, h.requests[0].key: 1})
        self.assertEqual((r.status, r.answers, r.needs), ("needs_evidence", {}, (h.requests[1].key,)))


class AuditTests(TestCase):
    def setUp(self):
        self.fields = {"a": slot("raw")}
        self.direct = op("direct", ("raw",), "answer")
        self.other = op("other", ("fresh",), "answer")
        self.confirm = Task("subject", ("x",), confirm=("x",))

    def test_an_existing_answer_can_hide_a_missing_alternative(self):
        overlap = op("overlap", ("raw", "redundant"), "answer")
        app = domain(self.fields, [self.direct, self.other, overlap])
        r = app.run(task("x"), {"a": 7})
        self.assertEqual((r.status, r.gaps), ("resolved", ()))
        report = app.reflect(task("x"), r)
        self.assertEqual(report.findings[0].shared, ("a",))
        self.assertEqual(report.findings[0].reason, "single_path")
        h = report.hypotheses[report.recommended[0]]
        self.assertEqual([q.field for q in h.requests], [slot("fresh")])
        self.assertEqual(len(h.routes), 2)
        new = app.expand(report, version="2")
        same = new.run(self.confirm, reader=lambda *_: supplied(7, "copy"))
        self.assertEqual(same.status, "needs_confirmation")
        self.assertEqual(new.reflect(self.confirm, same).findings[0].reason, "needs_sources")
        self.assertFalse(new.reflect(self.confirm, same).hypotheses)
        independent = new.run(self.confirm, reader=lambda _, a: supplied(7, a.key))
        self.assertEqual(independent.status, "resolved")
        self.assertFalse(new.reflect(self.confirm, independent).hypotheses)

    def test_changing_an_expression_does_not_remove_the_shared_observation(self):
        app = domain(self.fields, [self.direct, replace(self.direct, key="again"),
                                   op("overlap", ("raw", "extra"), "answer")])
        report = app.reflect(self.confirm)
        self.assertEqual(report.findings[0].reason, "shared_inputs")
        self.assertFalse(report.hypotheses)

    def test_pairwise_overlap_even_without_one_universal_input(self):
        app = domain({k: slot(k) for k in "abc"},
                     [op(pair, tuple(pair), "answer") for pair in ("ab", "ac", "bc")])
        report = app.reflect(self.confirm)
        finding, = report.findings
        self.assertEqual((finding.reason, finding.shared), ("shared_inputs", ()))
        self.assertFalse(report.hypotheses)

    def test_report_does_not_copy_values_quotes_or_source_ids(self):
        app = domain(self.fields, [replace(self.direct, derive=lambda args: args[0],
                                           verify=lambda *_: True), self.other])
        t = task("x")
        observation = Observation("known", "private-value", "private-source", "private-quote")
        result = app.run(t, reader=lambda *_: observation)
        self.assertEqual(result.answers, {"x": "private-value"})
        report = app.reflect(t, result)
        self.assertTrue(report.hypotheses)
        self.assertNotIn("private-", json.dumps(report.to_dict()))

    def test_unary_rule_cannot_borrow_an_unrelated_second_slot(self):
        app = domain(self.fields, [self.direct, op("pair", ("raw", "raw"), "answer")])
        report = app.reflect(self.confirm)
        self.assertEqual(report.findings[0].reason, "single_path")
        self.assertFalse(report.hypotheses)

    def test_model_abstention_is_not_a_rejected_theory(self):
        app = domain(self.fields, [self.direct, self.other])
        t = task("x")

        def call(request):
            step, = request["candidates"]
            self.assertEqual(step["operator"], "direct")
            self.assertEqual(step["field"], {"unit": "unit", "role": "answer", "scope": "object"})
            return {"proposals": []}

        result = app.run(t, {"a": 2}, proposer=ModelProposer(call))
        self.assertEqual(result.status, "no_candidate")
        report = app.reflect(t, result)
        self.assertEqual((report.findings[0].reason, report.findings[0].blocked), ("not_proposed", ()))
        self.assertFalse(report.hypotheses)

    def test_two_new_branches_are_required_for_confirmation_from_scratch(self):
        app = domain({"a": slot("unrelated")}, [self.direct, self.other])
        report = app.reflect(self.confirm)
        h, = report.hypotheses
        self.assertEqual(len(h.requests), 2)
        self.assertEqual(len(h.routes), 2)
        new = app.expand(report, version="2")
        r = new.run(self.confirm, reader=lambda _, a: supplied(3, a.key))
        self.assertEqual(r.answers, {"x": 3})
        self.assertFalse(domain({"a": slot("unused")}, [self.other]).reflect(self.confirm).hypotheses)

    def test_existing_question_needs_evidence_not_an_extra_dimension(self):
        app = domain(self.fields, [self.direct, self.other])
        t = task("x")
        report = app.reflect(t, app.run(t))
        self.assertEqual(report.findings[0].reason, "needs_evidence")
        self.assertEqual(report.findings[0].missing, ("a",))
        self.assertFalse(report.hypotheses)

    def test_rejected_method_is_not_the_basis_for_the_next_suggestion(self):
        app = domain(self.fields, [replace(self.direct, verify=lambda *_: False), self.other])
        t = task("x")
        r = app.run(t, {"a": 2})
        report = app.reflect(t, r)
        self.assertEqual(report.findings[0].reason, "blocked")
        self.assertEqual(report.findings[0].blocked, ("x=direct(a)",))
        h, = report.hypotheses
        self.assertEqual(len(h.routes), 1)
        self.assertNotIn("a", h.routes[0].observations)
        new = app.expand(report, version="2")
        r = new.run(t, {"a": 2, h.requests[0].key: 4})
        self.assertEqual(r.answers, {"x": 4})

    def test_hard_stops_do_not_trigger_an_extension(self):
        app = domain(self.fields, [self.direct, self.other])
        t = task("x")
        for result in (app.run(t, reader=lambda *_: Observation("outside", source="s")),
                       app.run(t, reader=lambda *_: Observation("conflict", source="s")),
                       app.run(t, {"a": 1}, limits=Limits(read_budget=0)),
                       app.run(t, {"a": 1}, limits=Limits(checks=0))):
            report = app.reflect(t, result)
            self.assertFalse(report.complete)
            self.assertFalse(report.hypotheses)
            self.assertEqual(report.findings[0].reason, result.status)

    def test_manual_rules_allow_diagnosis_without_inventing_types(self):
        app = engine(rule("x", "a"))
        t = task("x")
        report = app.reflect(t, app.run(t, {"a": 1}))
        self.assertEqual(report.findings[0].reason, "single_path")
        self.assertFalse(report.hypotheses)


class ChoiceTests(TestCase):
    def setUp(self):
        self.app = domain({"a": slot("raw")},
                          [op("first", ("left",), "x"), op("second", ("right",), "y"),
                           op("shared_x", ("common",), "x"), op("shared_y", ("common",), "y")],
                          {"x": slot("x"), "y": slot("y")})
        self.task = task("x", "y")

    def test_joint_recommendation_adds_one_dimension_for_two_goals(self):
        report = self.app.reflect(self.task)
        self.assertTrue(report.complete and report.optimal)
        self.assertEqual(len(report.hypotheses), 4)
        selected = [report.hypotheses[i] for i in report.recommended]
        self.assertEqual([h.requests[0].field.role for h in selected], ["common", "common"])
        new = self.app.expand(report, version="2")
        self.assertEqual(len(new.axes), 2)
        r = new.run(self.task, {selected[0].requests[0].key: 9})
        self.assertEqual((r.spent, r.answers), (1, {"x": 9, "y": 9}))

    def test_bounded_search_and_expansion_are_explicit(self):
        short = self.app.reflect(self.task, limits=Limits(search_limit=1))
        self.assertTrue(short.complete)
        self.assertFalse(short.optimal)
        limited = self.app.reflect(self.task, limits=Limits(route_limit=1))
        self.assertFalse(limited.complete)
        self.assertEqual(limited.findings[0].reason, "route_limit")
        app = domain({"a": slot("raw")}, self.app.domain.operators,
                     self.app.domain.targets, max_rules=1)
        report = app.reflect(self.task)
        self.assertFalse(report.complete)
        self.assertEqual(report.findings[0].reason, "rule_limit")

    def test_stale_or_altered_hypotheses_cannot_be_adopted(self):
        old = self.app.run(self.task)
        with self.assertRaises(ValueError):
            self.app.reflect(replace(self.task, revision="other"), old)
        report = self.app.reflect(self.task)
        with self.assertRaises(ValueError):
            self.app.expand(report, version="1")
        with self.assertRaises(ValueError):
            self.app.expand(report, version="2", selected=(-1,))
        with self.assertRaises(ValueError):
            self.app.expand(report, version="2", axes={"unused": Axis("new", "new")})
        h = report.hypotheses[0]
        altered = replace(h, requests=(replace(h.requests[0], field=slot("invented")),))
        with self.assertRaises(ValueError):
            self.app.expand(replace(report, hypotheses=(altered,)), version="2", selected=(0,))
        new = self.app.expand(report, version="2", selected=(0,))
        with self.assertRaises(ValueError):
            new.expand(report, version="3")
        with self.assertRaises(ValueError):
            new.reflect(self.task, old)
