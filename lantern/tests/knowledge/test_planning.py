"""Planning uses synthetic fixtures only. No review or state escapes the tests."""

from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
from itertools import combinations
import json
import unittest
from unittest.mock import Mock

from lantern import AxisQualityStore, AxisSpec, Limits
from lantern.examples import clis_selection as example
from lantern.framework import Observation
from lantern.framework.knowledge import Behavior, CLISGraph, Confirmation, DependencyPath
from lantern.framework.knowledge.planning import _choices


def _graph(disabled=()):
    bindings = []
    nodes, edges = example.drafts()
    for item, edge in zip(example.bindings(), edges):
        if ("edge", edge.key + "@1") in disabled or ("principle", item.rule.principle.key) in disabled:
            item = replace(item, rule=replace(item.rule, applies=lambda _: False))
        bindings.append(item)
    graph = CLISGraph(bindings=bindings, review=lambda sheet: Confirmation("test-only", sheet.digest))
    graph.add(nodes=nodes, edges=edges)
    return graph


def _subsets(items):
    for size in range(1, len(items) + 1):
        yield from combinations(items, size)


def _losses(choice):
    return {(x.kind, x.key): x.lost_goals for x in choice.losses}


class PlanningTests(unittest.TestCase):
    def setUp(self):
        self.graph = _graph()
        self.task = example.request()

    def plan(self, **updates):
        task = replace(self.task, **updates)
        sources = {a.key: example.SOURCES[a.key] for a in task.axes}
        return self.graph.plan(task, context=example.SCOPE, sources=sources, origins=example.ORIGINS)

    def run_plan(self, plan, *, reader=example.observe, **updates):
        return self.graph.project(replace(self.task, **updates), context=example.SCOPE,
                                  reader=reader, plan=plan)

    def test_cheapest_route_not_in_minimum_preserving_set(self):
        before = self.graph.digest
        plan = self.plan()
        self.assertEqual(plan.status, "ready")
        self.assertEqual((plan.baseline.axes, plan.baseline.cost), (("a",), 1))
        self.assertEqual((plan.preserving.axes, plan.preserving.cost), (("b", "c"), 4))
        self.assertEqual(plan.selected, plan.preserving)
        self.assertFalse(plan.selected.losses)
        self.assertEqual(plan.full.cost, 5)
        self.assertEqual(plan.baseline.total_extra, 4)
        self.assertEqual(_losses(plan.baseline), {
            ("observation", "a"): ("truth",), ("source", "值班日志"): ("truth",),
            ("edge", "a_map@1"): ("truth",), ("principle", "code"): ("truth",),
        })
        self.assertEqual(self.graph.digest, before)
        self.assertNotIn("secret", json.dumps(self.plan(documents={"原件": "secret"}).to_dict()))
        self.assertEqual(self.plan(axes=self.task.axes[::-1]).selected, plan.selected)
        with redirect_stdout(StringIO()) as stream:
            example.run(self.graph)
        self.assertIn("('b', 'c')", stream.getvalue())
        self.assertIn("principle code", stream.getvalue())
        self.assertIn("停止检查 stable", stream.getvalue())
        self.assertIn("停止检查 counterexample", stream.getvalue())
        self.assertIn("追问 paths，读取 ('a', 'b')，支出 3，本地试算 4 次，结果 read_limit", stream.getvalue())
        self.assertIn("追问 budget，读取 ('a', 'c')，支出 4，本地试算 8 次，结果 resolved", stream.getvalue())
        self.assertIn("实际读取 ('a', 'c')，新试算 6 次，复用 0 次，结果 read_limit", stream.getvalue())
        self.assertIn("实际读取 ('a', 'c')，新试算 6 次，复用 2 次，结果 resolved", stream.getvalue())

    def test_planning_never_evaluates_the_registered_rules(self):
        sentinel = Mock(side_effect=AssertionError("executed while planning"))
        bindings = tuple(replace(item, rule=replace(item.rule, derive=sentinel, verify=sentinel,
                                                    applies=sentinel)) for item in example.bindings())
        graph = CLISGraph(bindings=bindings, review=lambda sheet: Confirmation("test", sheet.digest))
        nodes, edges = example.drafts()
        graph.add(nodes=nodes, edges=edges)
        first = graph.plan(replace(self.task, facts={"a": "I"}), context=example.SCOPE)
        second = graph.plan(replace(self.task, facts={"a": "O"}), context=example.SCOPE)
        self.assertEqual(first, second)
        sentinel.assert_not_called()

    def test_budget_changes_risk_but_never_silently_omits_a_goal(self):
        for budget, expected in ((0, None), (1, ("a",)), (2, ("a",)), (3, ("a", "b")), (4, ("b", "c"))):
            plan = self.plan(limits=Limits(read_budget=budget))
            self.assertEqual(plan.selected and plan.selected.axes, expected)
            self.assertEqual(plan.preserving.cost, 4)
            if budget == 0:
                self.assertEqual(plan.status, "insufficient_budget")
            if budget == 3:
                self.assertEqual(_losses(plan.selected), {("source", "值班日志"): ("truth",)})
        task = replace(self.task, goals=("truth", "a"), limits=Limits(read_budget=3))
        plan = self.graph.plan(task, context=example.SCOPE, sources=example.SOURCES, origins=example.ORIGINS)
        self.assertIn("a", plan.selected.axes)
        self.assertEqual(_losses(plan.full)[("observation", "a")], ("a",))
        self.assertEqual(plan.preserving.cost, 5)

    def test_priority_affects_real_read_order_without_hiding_a_conflict(self):
        def order(trial):
            return [key for cycle in trial.response.result.cycles for key in cycle.observed]

        plain = self.run_plan(None)
        plan = self.plan()
        trial = self.run_plan(plan)
        self.assertEqual(order(plain), ["a", "b", "c"])
        self.assertEqual(order(trial), ["b", "c", "a"])
        self.assertEqual(plain.response.result.answers, trial.response.result.answers)
        self.assertEqual(trial.response.result.spent, 5)
        self.assertIsNone(plain.comparison)
        self.assertFalse(trial.comparison.source_mismatches)
        self.assertEqual(trial.comparison.additional, ("a",))
        self.assertEqual(trial.comparison.read_order, ("b", "c", "a"))
        self.assertFalse(trial.comparison.new_losses)
        self.assertFalse(trial.response.result.cycles[0].request_optimal)

        def disagree(task, axis):
            reading = example.observe(task, axis)
            return replace(reading, value="O", quote="甲栏为 O") if axis.key == "a" else reading

        conflict = self.run_plan(plan, reader=disagree)
        self.assertEqual(conflict.response.result.status, "conflict")
        self.assertFalse(conflict.response.result.answers)
        limits = Limits(read_budget=4)
        limited = self.run_plan(self.plan(limits=limits), limits=limits)
        self.assertEqual(order(limited), ["b", "c"])
        self.assertEqual(limited.response.result.status, "read_limit")
        self.assertEqual(limited.comparison.pending_goals, ("truth",))
        self.assertFalse(limited.response.result.answers)
        self.assertIn("a", limited.response.result.needs)

    def test_guards_and_hints_never_read_unapproved_or_retired_axes(self):
        store = AxisQualityStore().register(AxisSpec(self.task.axes[1]), status="retired")
        plan = self.plan(quality_store=store)
        self.assertEqual(plan.excluded_axes, ("b",))
        self.assertNotIn("b", plan.selected.axes)
        self.assertEqual(_losses(plan.full), {("principle", "code"): ("truth",)})
        reader = Mock(wraps=example.observe)
        trial = self.run_plan(plan, quality_store=store, reader=reader)
        self.assertEqual(trial.response.excluded_axes, ("b",))
        self.assertEqual([call.args[1].key for call in reader.call_args_list], ["a", "c"])
        reader.reset_mock()
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.run_plan(plan, reader=reader)
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.run_plan(self.plan(), revision="2", reader=reader)
        prior = self.plan()
        self.graph.add(edges=(replace(example.drafts()[1][0], key="again", rule=None),))
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.run_plan(prior, reader=reader)
        reader.assert_not_called()

    def test_incomplete_search_cannot_be_applied_as_an_optimum(self):
        for limits, status in ((Limits(route_limit=1), "route_limit"),
                               (Limits(search_limit=2), "search_limit"),
                               (Limits(read_budget=0), "insufficient_budget")):
            plan = self.plan(limits=limits)
            self.assertEqual(plan.status, status)
            self.assertIsNone(plan.selected)
            with self.assertRaisesRegex(ValueError, "no complete"):
                self.run_plan(plan, limits=limits)
        with self.assertRaises(TypeError):
            self.run_plan(self.plan().to_dict())

    def test_unknown_provenance_cannot_make_unmapped_axes_look_independent(self):
        plan = self.graph.plan(self.task, context=example.SCOPE, sources={"a": "副本", "b": "副本"})
        self.assertEqual(plan.unmapped, ("c",))
        self.assertTrue(all(not path.sources for path in plan.paths))
        with self.assertRaises(ValueError):
            self.graph.plan(self.task, context=example.SCOPE, sources={"x": "missing"})
        facts = replace(self.task, facts={"a": "I", "b": "开", "c": "I"})
        plan = self.graph.plan(facts, context=example.SCOPE)
        self.assertEqual(_losses(plan.full), {("source", facts.subject): ("truth",)})
        with self.assertRaisesRegex(ValueError, "task subject"):
            self.graph.plan(facts, context=example.SCOPE, sources=example.SOURCES)

    def test_live_sources_win_over_predictions_and_aliases_carry_into_check(self):
        def other_source(task, axis):
            obs = example.observe(task, axis)
            return replace(obs, source="新原件") if axis.key == "c" else obs

        trial = self.run_plan(self.plan(), reader=other_source)
        self.assertEqual(trial.comparison.source_mismatches, ("c",))
        outcome = Behavior(trial.response.projection_id, "truth", "独立检验", 1, "外部记录")
        for bad in ("值班日志", "新原件"):
            with self.assertRaisesRegex(ValueError, "separate source"):
                trial.check(replace(outcome, source=bad))
        with self.assertRaisesRegex(ValueError, "contradict"):
            trial.check(outcome, origins={"日志乙栏": "任意新名字"})
        report = trial.check(outcome)
        self.assertIn("值班日志", report.input_sources)
        self.assertNotIn("独立表", report.input_sources)

    def test_execution_reports_new_common_principle_when_an_alternative_fails(self):
        def missing(task, axis):
            return Observation("unknown") if axis.key == "b" else example.observe(task, axis)

        trial = self.run_plan(self.plan(), reader=missing)
        comparison = trial.comparison
        self.assertEqual((comparison.selected_cost, comparison.spent), (4, 5))
        self.assertEqual([(w.kind, w.key, w.lost_goals) for w in comparison.new_losses],
                         [("principle", "code", ("truth",))])
        report = trial.check(Behavior(trial.response.projection_id, "truth", "复测", 1, "复测原件"))
        self.assertEqual(report.inspections[1].common_principles, ("code",))
        self.assertFalse(report.inspections[1].edges)
        self.assertFalse(report.inspections[1].common_sources)
        no_reads = self.run_plan(self.plan(), reader=lambda *_: Observation("unknown"))
        self.assertEqual(no_reads.comparison.unsupported_goals, ("truth",))
        self.assertFalse(no_reads.comparison.new_losses)

    def test_early_stop_exposes_unchecked_routes_and_unread_selected_axes(self):
        limits = Limits(review="available")
        trial = self.run_plan(self.plan(limits=limits), limits=limits)
        self.assertEqual(trial.comparison.status, "resolved")
        self.assertEqual(trial.comparison.pending_goals, ("truth",))
        self.assertEqual(trial.comparison.unread, ("c",))
        self.assertEqual(trial.comparison.spent, 2)
        self.assertEqual(len(trial.comparison.new_losses), 4)

    def test_all_single_withdrawals_against_actual_projection(self):
        # Independent intervention: stop the reader or fail the host rule's
        # applicability check, with no call to the planner's loss function.
        events = [None, *(("edge", k + "_map@1") for k in "abc"),
                  *(("observation", k) for k in "abc"),
                  ("source", "值班日志"), ("source", "独立表"),
                  ("principle", "manual"), ("principle", "code")]
        for axes in _subsets(self.task.axes):
            plan = self.plan(axes=axes)
            predicted = _losses(plan.full)
            for event in events:
                def read(task, axis):
                    root = "独立表" if axis.key == "c" else "值班日志"
                    if event in (("observation", axis.key), ("source", root)):
                        return Observation("unknown")
                    return example.observe(task, axis)

                graph = _graph((event,))
                trial = graph.project(replace(self.task, axes=axes), context=example.SCOPE, reader=read)
                result = trial.response.result
                self.assertEqual(result.status == "resolved", event not in predicted, (axes, event))
                if result.status == "resolved":
                    self.assertEqual(result.answers["truth"], 1)
                else:
                    self.assertNotIn("truth", result.answers)

    def test_alternative_route_can_fail_its_conditions_or_change_the_answer(self):
        # Before reading, the other paths merely *could* work. In available
        # mode, a short first proof may also conceal a conflicting reading.
        limits = Limits(review="available")
        self.assertFalse(self.plan(limits=limits).full.losses)

        def reader(task, axis):
            if axis.key == "a":
                return Observation("unknown")
            return example.observe(task, axis)

        ordinary = self.run_plan(None, limits=limits)
        recovered = self.run_plan(None, limits=limits, reader=reader)
        self.assertEqual(ordinary.response.result.answers, recovered.response.result.answers)
        self.assertNotEqual(ordinary.response.claims[0]["rule_refs"], recovered.response.claims[0]["rule_refs"])

        def disagree(task, axis):
            obs = example.observe(task, axis)
            return replace(obs, value="关", quote="乙栏为关") if axis.key == "b" else obs

        def withdraw_a(task, axis):
            return Observation("unknown") if axis.key == "a" else disagree(task, axis)

        first = self.run_plan(None, limits=limits, reader=disagree)
        self.assertEqual(first.response.result.answers["truth"], 1)
        rerun = self.run_plan(None, limits=limits, reader=withdraw_a)
        self.assertEqual(rerun.response.result.answers["truth"], 0)
        self.assertEqual(self.run_plan(None, reader=disagree).response.result.status, "conflict")
        self.assertEqual(self.run_plan(None, reader=withdraw_a).response.result.status, "conflict")
        graph = _graph((("edge", "b_map@1"), ("edge", "c_map@1")))
        self.assertFalse(graph.plan(self.task, context=example.SCOPE).full.losses)
        trial = graph.project(self.task, context=example.SCOPE, reader=reader)
        self.assertNotEqual(trial.response.result.status, "resolved")


class ExhaustiveSelectionTests(unittest.TestCase):
    """An independent oracle tries every axis subset and removes each dependency."""

    def test_union_search_against_every_subset_and_single_failure(self):
        costs = {"a": 1, "b": 2, "c": 2}
        roots = {"a": ("x",), "b": ("x", "y"), "c": ("z",)}

        def scenario(goal, inputs):
            label = goal + "".join(inputs)
            sources = {s for axis in inputs for s in roots[axis]}
            return DependencyPath(goal, inputs, (label,), (inputs[0],), tuple(sorted(sources)))

        def families():
            # All non-empty subsets of the seven possible conjunctions.
            for family in _subsets(tuple(_subsets("abc"))):
                yield tuple(scenario("one", keys) for keys in family)
            # Two goals sharing arbitrary subsets of the three single-axis paths.
            for first in _subsets("abc"):
                for second in _subsets("abc"):
                    yield (tuple(scenario("one", (x,)) for x in first)
                           + tuple(scenario("two", (x,)) for x in second))

        checked = 0
        for paths in families():
            goals = tuple(sorted({p.goal for p in paths}))
            attributes = ("edges", "principles", "observations", "sources")
            events = {(attr, key) for p in paths for attr in attributes for key in getattr(p, attr)}

            def survivors(axes, event=None):
                return {p.goal for p in paths if set(p.observations) <= set(axes)
                        and (event is None or event[1] not in getattr(p, event[0]))}

            reference = {event: survivors(costs, event) for event in events}
            options = []
            for axes in _subsets(costs):
                if survivors(axes) != set(goals):
                    continue
                losses = [len(reference[e] - survivors(axes, e)) for e in events]
                cost = sum(costs[x] for x in axes)
                options.append((max(losses), sum(losses), cost, len(axes), axes))
            for budget in range(sum(costs.values()) + 1):
                status, _, baseline, preserving, selected = _choices(paths, goals, costs, budget, 100)
                eligible = [score for score in options if score[2] <= budget]
                self.assertEqual(baseline.axes, min(score[2:] for score in options)[-1])
                self.assertEqual(preserving.axes, min(score[2:] for score in options if score[1] == 0)[-1])
                if eligible:
                    self.assertEqual(status, "ready")
                    self.assertEqual((selected.worst_extra, selected.total_extra, selected.cost,
                                      len(selected.axes), selected.axes), min(eligible))
                else:
                    self.assertEqual((status, selected), ("insufficient_budget", None))
                checked += 1
        self.assertEqual(checked, 1056)
