"""Synthetic, in-memory authorities exercise the host boundary. No live approvals."""

from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys
import unittest
from unittest.mock import patch

from lantern import Axis, JsonStateStore, Principle, ProjectionPlugin, ProjectionRequest, Rule
from lantern.examples import clis_demo as demo
from lantern.framework import Observation
from lantern.framework.knowledge import (
    QUESTIONS, Behavior, Binding, CLISGraph, Concept, Confirmation, DirectCheck, Edge,
)


def _mock_confirmation(sheet):
    return Confirmation("unit-test-only", sheet.digest)


def observed(trial, actual=1, source="独立复测单"):
    return Behavior(trial.response.projection_id, "truth", "模拟独立复测", actual, source)


class CLISTests(unittest.TestCase):
    def setUp(self):
        self.nodes, self.edges = demo.drafts()

    def graph(self, review=_mock_confirmation):
        graph = CLISGraph(review=review, bindings=demo.bindings())
        graph.add(nodes=self.nodes, edges=self.edges)
        return graph

    @staticmethod
    def project(graph):
        return graph.project(demo.request(), context=demo.SCOPE, reader=demo.observe)

    def test_default_denial_and_content_bound_confirmation(self):
        graph = CLISGraph(bindings=demo.bindings())
        draft = graph.preview(nodes=self.nodes, edges=self.edges)
        self.assertEqual(graph.version, 0)
        self.assertFalse(graph.nodes)
        self.assertFalse(graph.edges())
        with self.assertRaises(TypeError):
            Concept(**self.nodes[0].to_dict(), approved=True)
        with self.assertRaises(TypeError):
            Edge(**self.edges[0].to_dict(), confirmed=True)
        for decision in (None, lambda _: True, lambda _: {"approved": True}, lambda _: None,
                         lambda _: Confirmation("wrong-content", draft.digest)):
            graph = CLISGraph(review=decision, bindings=demo.bindings())
            nodes = (replace(self.nodes[0], definition="changed"), *self.nodes[1:])
            with self.assertRaises(PermissionError):
                graph.add(nodes=nodes, edges=self.edges)
            self.assertEqual(graph.history, ())
            self.assertEqual(graph.nodes, {})
            self.assertFalse(graph.edges())

    def test_structural_checks_before_review(self):
        graph = CLISGraph(review=lambda _: self.fail("invalid input reached review"), bindings=demo.bindings())
        edge = self.edges[1]
        for field in ("explanation", "context", "operation", "transfer", "boundary", "verification", "source"):
            with self.assertRaises(ValueError):
                replace(edge, **{field: " "})
        for invalid in (True, None, -0.01, 1.01, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                replace(edge, confidence=invalid)
            with self.assertRaises(ValueError):
                replace(self.nodes[0], confidence=invalid)
        for bad in (replace(edge, kind="?"), replace(edge, end="missing"),
                    replace(edge, rule="unknown"), replace(edge, start="b"),
                    replace(edge, kind="回环"), replace(edge, context="different")):
            with self.assertRaises(ValueError):
                graph.add(nodes=self.nodes, edges=(self.edges[0], bad, *self.edges[2:]))
        with self.assertRaises(ValueError):
            graph.add(nodes=self.nodes, edges=(edge,))
        with self.assertRaises(ValueError):
            graph.add(nodes=self.nodes, edges=(*self.edges, edge))
        self.assertEqual(graph.version, 0)

    def test_all_seven_kinds_can_guide_questions_without_granting_an_inference(self):
        self.assertEqual(tuple(QUESTIONS), ("推演", "对立", "回环", "包含", "映射", "转化", "协同"))
        graph = CLISGraph(review=_mock_confirmation)
        # Exercise the schema, without asserting real-world meaning for any pair.
        a, b = self.nodes[:2]
        edges = tuple(replace(self.edges[0], key=str(i), kind=kind)
                      for i, kind in enumerate(QUESTIONS))
        graph.add(nodes=(a, b), edges=edges)
        self.assertEqual(len(graph.edges(node=a.key)), 7)
        self.assertEqual(len(graph.edges(kind="映射", context=demo.SCOPE)), 1)
        self.assertEqual(graph.edges(context="different"), ())
        self.assertEqual({q[0] for q in graph.questions().values()}, set(QUESTIONS.values()))
        self.assertEqual(len(graph.nodes["a"].aliases), 1)
        with self.assertRaisesRegex(ValueError, "no grounded"):
            graph.project(ProjectionRequest("x", ("a",), axes=(Axis("log", "who"),)), context=demo.SCOPE)
        with self.assertRaises(ValueError):
            CLISGraph(extra_questions={"推演": "replace"})
        with self.assertRaises(ValueError):
            CLISGraph(extra_questions={"?": ""})

    def test_complete_loop_revises_the_edge_and_reprojects_the_original_material(self):
        graph = self.graph()
        trial = self.project(graph)
        response = trial.response
        self.assertEqual(response.result.answers, {"truth": 0})
        self.assertEqual(response.claims[0]["rule_refs"], ["infer@1"])
        report = trial.check(observed(trial))
        self.assertEqual(report.verdict, "counterexample")
        self.assertEqual(report.used, ("infer@1",))
        self.assertIn("compare_b@1", report.omitted)
        self.assertEqual(report.inspections[1].edges, report.used)
        self.assertEqual(len(report.evidence_refs), 2)
        self.assertTrue(all(s.action.strip() and s.conclusion.strip() for s in report.inspections))
        self.assertEqual(graph.version, 1)
        amended = demo.replacement(self.edges[1])
        revision = trial.correct(amended)
        self.assertEqual(revision.change.feedback, report)
        self.assertIsNone(graph.history[0].correction)
        for text in (report.behavior.source, amended.explanation, amended.operation, "预期为 0", "结果为 1"):
            self.assertIn(text, revision.correction)
        self.assertEqual(revision.change.previous, self.edges[1])
        self.assertEqual(revision.change.parent, report.graph_digest)
        self.assertEqual([e.ref for e in graph.versions("infer")], ["infer@1", "infer@2"])
        self.assertEqual(graph.versions("infer")[0].edge, self.edges[1])
        self.assertEqual(graph.edges(kind="映射")[0].version, 1)
        after = self.project(graph)
        self.assertNotEqual(after.response.result.version, response.result.version)
        self.assertEqual(after.response.claims[0]["rule_refs"], ["infer@2"])
        self.assertEqual(after.response.result.answers, {"truth": 1})
        self.assertEqual(response.result.answers, {"truth": 0})
        with self.assertRaisesRegex(ValueError, "separate source"):
            after.check(observed(after))
        self.assertEqual(after.check(observed(after, source="同一开关的另一份独立复测")).verdict, "consistent")
        with self.assertRaisesRegex(ValueError, "stale"):
            trial.correct(amended)

    def test_revision_sources_follow_only_the_revised_edge_across_versions(self):
        graph = self.graph()
        trial = self.project(graph)
        trial.check(observed(trial, source="复测摘录"), origins={"复测摘录": "第一次原件"})
        amended = demo.replacement(self.edges[1])
        trial.correct(amended)
        after = self.project(graph)
        for source in ("复测摘录", "第一次原件", "另一个副本"):
            with self.assertRaisesRegex(ValueError, "separate source"):
                after.check(observed(after, source=source), origins={"另一个副本": "第一次原件"})
        after.check(observed(after, source="第二次原件"))
        after.correct(replace(amended, confidence=0.9))
        third = self.project(graph)
        with self.assertRaisesRegex(ValueError, "separate source"):
            third.check(observed(third, source="第一次原件"))
        self.assertEqual(set(graph.versions("infer")[-1].revision_sources),
                         {"复测摘录", "第一次原件", "第二次原件"})
        self.assertFalse(graph.versions("locate")[-1].revision_sources)

    def test_correction_needs_fresh_review_and_rejection_never_mutates_old_graph(self):
        graph = self.graph(lambda c: _mock_confirmation(c) if c.version == 1 else None)
        trial = self.project(graph)
        before = graph.digest
        amended = demo.replacement(self.edges[1])
        with self.assertRaises(ValueError):
            trial.correct(amended)
        trial.check(observed(trial))
        with self.assertRaises(ValueError):
            graph.add(edges=(amended,))
        with self.assertRaises(ValueError):
            trial.correct(replace(self.edges[0], confidence=0.3))
        with self.assertRaises(ValueError):
            trial.correct(replace(amended, start="log"))
        with self.assertRaises(ValueError):
            trial.correct(self.edges[1])
        with self.assertRaises(PermissionError):
            trial.correct(amended)
        self.assertEqual(graph.digest, before)
        self.assertEqual(self.project(graph).response.result.answers, {"truth": 0})

    def test_external_outcome_identity_independence_and_depth(self):
        graph = self.graph()
        trial = self.project(graph)
        feedback = observed(trial)
        for bad in (replace(feedback, goal="a"), replace(feedback, projection_id="other"),
                    replace(feedback, source="甲表"), replace(feedback, source=demo.SOURCE),
                    replace(feedback, actual=True)):
            with self.assertRaises(ValueError):
                trial.check(bad)
        with self.assertRaisesRegex(ValueError, "separate source"):
            trial.check(feedback, origins={feedback.source: "甲表"})
        for depth in (True, 0, -1, 3, 1.0):
            with self.assertRaises(ValueError):
                trial.check(feedback, depth=depth)
        report = trial.check(feedback, depth=1)
        self.assertEqual(len(report.inspections), 1)
        with self.assertRaises(ValueError):
            trial.check(feedback)
        missing = graph.project(demo.request(), context=demo.SCOPE)
        with self.assertRaises(ValueError):
            missing.check(observed(missing))

    def test_direct_operation_can_revise_a_structural_edge_without_inventing_a_rule(self):
        graph = self.graph()
        edge = self.edges[0]
        check = DirectCheck(graph.digest, "locate@1", "批次甲", "对照编号与时间",
                            1, 2, "独立设备清单", "同一名称对应两台设备")
        changed = replace(edge, boundary="同名时须按序列号和时间核实", confidence=0.5)
        with self.assertRaises(ValueError):
            graph.correct_observation(changed, replace(check, edge_ref="infer@1"))
        with self.assertRaises(ValueError):
            graph.correct_observation(changed, check, origins={"独立设备清单": edge.source})
        with self.assertRaises(ValueError):
            graph.correct_observation(replace(self.edges[2], confidence=0.2), check)
        update = graph.correct_observation(changed, check)
        self.assertEqual(update.change.feedback, check)
        self.assertIn("置信度由「1」改为「0.5」", update.correction)
        self.assertEqual(graph.questions(kind="映射")["locate@2"][2], changed.boundary)
        self.assertIsNone(graph.versions("locate")[-1].edge.rule)
        with self.assertRaisesRegex(ValueError, "separate source"):
            graph.correct_observation(edge, replace(check, graph_digest=graph.digest, edge_ref="locate@2"))
        with self.assertRaises(ValueError):
            graph.correct_observation(changed, check)

    def test_chain_and_alternative_routes_inspect_real_supported_paths(self):
        # The second path may use a different source, but both depend on the
        # same final link. Disabling one prefix does not remove all support.
        def link(key, start, end):
            principle = Principle(key, "测试", "相同编码", "同一时刻", "值相同", "值不同", "规范")
            return Binding("对照", "映射", Rule(
                key, (start,), end, "怎样转写", principle, lambda values: values[start],
                lambda values, y: y == values[start]))

        links = [link("first", "a", "mid"), link("second", "b", "mid"),
                 link("final", "mid", "truth")]
        graph = CLISGraph(review=_mock_confirmation, bindings=links)
        nodes = tuple(Concept(k, k, "记录", "说明", 1) for k in ("a", "b", "mid", "truth"))
        edges = tuple(replace(self.edges[0], key=b.rule.key, start=b.rule.inputs[0],
                              end=b.rule.output, context=b.context, rule=b.rule.key)
                      for b in links)
        graph.add(nodes=nodes, edges=edges)
        result = graph.project(ProjectionRequest(
            "对照", ("truth",), axes=(Axis("a", "A"), Axis("b", "B")), facts={"a": 0, "b": 0},
        ), context="对照")
        review = result.check(observed(result))
        self.assertEqual({tuple(p) for p in review.paths},
                         {("first@1", "final@1"), ("second@1", "final@1")})
        self.assertEqual(review.inspections[1].edges, ("final@1",))
        self.assertEqual(review.verdict, "counterexample")
        self.assertEqual(graph.version, 1)

    def test_distinct_paths_have_no_single_necessary_edge_and_cannot_vote_for_correctness(self):
        second = replace(demo.bindings()[1].rule, key="backup")
        graph = CLISGraph(review=_mock_confirmation,
                          bindings=(*demo.bindings(), Binding(demo.SCOPE, "推演", second)))
        alternate = replace(demo.replacement(self.edges[1]), key="backup", rule="backup")
        graph.add(nodes=self.nodes, edges=(*self.edges, alternate))
        inputs = replace(demo.request(), facts={"log": "甲", "a": 0, "b": 0, "c": 1})
        trial = graph.project(inputs, context=demo.SCOPE)
        report = trial.check(observed(trial))
        self.assertEqual(len(report.paths), 2)
        self.assertEqual(report.inspections[1].edges, ())
        self.assertEqual(report.inspections[1].common_observations, ("a",))
        self.assertEqual(report.inspections[1].common_sources, ("合成开关测量",))
        self.assertEqual(report.verdict, "counterexample")
        self.assertIn("合成开关测量", report.input_sources)

    def test_distinct_readings_can_be_copies_of_one_original(self):
        def binding(key):
            rule = Rule(key, (key,), "truth", "照录", demo.bindings()[0].rule.principle,
                        lambda x: x[key], lambda x, y: y == x[key])
            return Binding(demo.SCOPE, "推演", rule)

        def read(_task, axis):
            return Observation("known", 0, axis.key + "副本", "显示 0")

        graph = CLISGraph(review=_mock_confirmation, bindings=(binding("a"), binding("b")))
        edges = tuple(replace(self.edges[1], key=k, start=k, rule=k) for k in "ab")
        graph.add(nodes=(self.nodes[1], self.nodes[2], self.nodes[-1]), edges=edges)
        request = replace(demo.request(), axes=demo.request().axes[1:3])
        for origins, expected in (({}, ()), ({"a副本": "原表", "b副本": "原表"}, ("原表",))):
            trial = graph.project(request, context=demo.SCOPE, reader=read)
            report = trial.check(observed(trial), origins=origins)
            self.assertEqual(len(report.paths), 2)
            self.assertEqual(report.inspections[1].edges, ())
            self.assertEqual(report.inspections[1].common_observations, ())
            self.assertEqual(report.inspections[1].common_sources, expected)

    def test_host_model_only_receives_evidence_requests_and_reviewed_operations(self):
        calls = []

        def model(payload):
            calls.append(payload["operation"])
            if payload["operation"] == "observe":
                return {"axis": "log", "status": "known", "source": "日志",
                        "quote": "本次核准的是甲。", "value": "甲"}
            self.assertEqual([c["rule"] for c in payload["candidates"]], ["infer@1"])
            return {"proposals": [{"rule": "infer@1", "question": "核对甲",
                                    "prediction": "读数相同", "refutation": "读数不同"}]}

        request = replace(demo.request(), documents={"日志": "本次核准的是甲。"}, facts={"a": 0})
        graph = self.graph()
        trial = graph.project(request, context=demo.SCOPE, plugin=ProjectionPlugin(model_provider=model))
        self.assertEqual(calls, ["observe", "propose"])
        self.assertEqual(trial.response.result.answers["truth"], 0)
        self.assertEqual(graph.version, 1)
        self.assertEqual(trial.check(observed(trial)).used, ("infer@1",))

    def test_no_injection_via_request_and_no_context_leakage(self):
        graph = self.graph()
        base = demo.request()
        with self.assertRaises(ValueError):
            graph.project(base, context="unrelated")
        for request in (
            replace(base, rules=(demo.bindings()[1].rule,)),
            replace(base, facts={"truth": 0}),
            replace(base, axes=(*base.axes, Axis("unknown", "other"))),
            replace(base, goals=("unknown",)),
        ):
            with self.assertRaises(ValueError):
                graph.project(request, context=demo.SCOPE)

    def test_approved_archive_contains_history_feedback_and_no_callables(self):
        graph = self.graph()
        trial = self.project(graph)
        trial.check(observed(trial))
        trial.correct(demo.replacement(self.edges[1]))
        with TemporaryDirectory() as directory:
            store = JsonStateStore(Path(directory))
            graph.save(store, "fixture")
            saved = store.load("fixture")
            self.assertEqual(saved["digest"], graph.digest)
            self.assertEqual(saved["history"][1]["change"]["feedback"]["predicted"], 0)
            self.assertEqual(saved["history"][0]["confirmation"]["digest"], graph.history[0].change.digest)
            self.assertEqual(saved["corrections"], [
                {"version": 2, "edge": "infer", "text": graph.history[1].correction},
            ])
            self.assertNotIn("derive", json.dumps(saved))
        self.assertIn("infer@2", graph.to_dot())
        self.assertNotIn("infer@1", graph.to_dot())
        with self.assertRaises(TypeError):
            graph.nodes["a"] = self.nodes[0]

    def test_review_cannot_commit_over_a_new_parent(self):
        def review(sheet):
            if sheet.nodes[0].name == "核准日志":
                graph.add(nodes=(replace(self.nodes[0], name="另一套材料"), *self.nodes[1:]),
                          edges=self.edges)
            return _mock_confirmation(sheet)

        graph = CLISGraph(review=review, bindings=demo.bindings())
        with self.assertRaisesRegex(ValueError, "no longer matches"):
            graph.add(nodes=self.nodes, edges=self.edges)
        self.assertEqual(graph.version, 1)
        self.assertEqual(graph.nodes["log"].name, "另一套材料")


class CLISDemoTests(unittest.TestCase):
    def test_default_preview_has_no_approval_or_side_effects(self):
        out = StringIO()
        with patch.object(sys, "argv", ["clis_demo"]), redirect_stdout(out), \
                patch.object(demo, "_human_review") as review, patch.object(CLISGraph, "save") as save:
            demo.main()
        review.assert_not_called()
        save.assert_not_called()
        draft, message = out.getvalue().strip().rsplit("\n", 1)
        self.assertEqual(json.loads(draft)["version"], 1)
        self.assertIn("未写入关系网", message)

    def test_archive_requires_review_and_piped_input_cannot_approve(self):
        with TemporaryDirectory() as directory, patch.object(sys, "stdin", StringIO("确认\n")), \
                patch.object(demo, "_human_review") as review:
            for args in (["--archive", directory], ["--review", "--archive", directory]):
                with patch.object(sys, "argv", ["clis_demo", *args]), redirect_stderr(StringIO()), \
                        self.assertRaises(SystemExit) as error:
                    demo.main()
                self.assertEqual(error.exception.code, 2)
            review.assert_not_called()
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_cancelled_review_writes_nothing(self):
        out = StringIO()
        with TemporaryDirectory() as directory, patch.object(sys.stdin, "isatty", return_value=True), \
                patch.object(sys, "argv", ["clis_demo", "--review", "--archive", directory]), \
                patch("builtins.input", return_value=""), redirect_stdout(out):
            demo.main()
            self.assertEqual(list(Path(directory).iterdir()), [])
        self.assertIn("已确认版本数为 0", out.getvalue())
