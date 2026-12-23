"""Structural checks for synthesis, evidence scheduling and self-review."""

from dataclasses import replace
import json
from unittest import TestCase

from lantern.framework import (Axis, Field, Lantern, Limits, Observation, Operator, Proposal,
                        Task, synthesize)
from lantern.tests.support import BASIS, engine, op, rule, slot, supplied, task




class SynthesisTests(TestCase):
    def setUp(self):
        self.fields = {"a": slot("input"), "b": slot("other"), "c": slot("input", "elsewhere")}
        self.axes = tuple(Axis(k, k) for k in self.fields)
        self.ops = [op("pair", ("input", "other"), "middle"),
                    op("finish", ("middle",), "desired"),
                    op("irrelevant", ("input",), "unrelated")]

    def program(self, **options):
        return Lantern.from_types(self.axes, self.fields, self.ops, {"goal": slot("desired")},
                                  version="typed", **options)

    def test_target_role_instead_of_expression(self):
        app = self.program(depth=2)
        plan = app.plan(task("goal"))
        self.assertEqual(len(app.rules), 2)
        self.assertEqual([r.output for layer in plan.layers for r in layer], ["pair(a,b)", "goal"])
        self.assertEqual(plan.routes[0].observations, ("a", "b"))
        self.assertFalse(plan.gaps)
        result = app.run(task("goal"), {"a": 2, "b": 3}, reader=self.fail)
        self.assertEqual(result.answers, {"goal": 5})
        self.assertEqual(len(result.cycles), 2)
        self.assertEqual(result.audit[0].status, "one_path")
        json.dumps(result.to_dict())

    def test_no_implicit_conversions_or_use_of_unrelated_scope(self):
        for wrong in (slot("other", "x"), Field("other_unit", "other", "object")):
            self.fields["b"] = wrong
            result = self.program().run(task("goal"), reader=self.fail)
            self.assertEqual(result.status, "no_candidate")
            self.assertEqual(result.gaps[0].field, slot("other"))
            self.assertEqual(result.gaps[0].reason, "missing_field")
        with self.assertRaises(ValueError):
            Lantern.from_types(self.axes[:1], self.fields, self.ops, {"g": slot("desired")}, version="v")

    def test_depth_gap_and_explicit_limits(self):
        plan = self.program(depth=1).plan(task("goal"))
        self.assertEqual(plan.gaps[0].reason, "depth")
        self.assertEqual(plan.gaps[0].field, slot("middle"))
        with self.assertRaises(ValueError):
            self.program(max_rules=1)
        result = self.program().run(task("goal"), reader=self.fail, limits=Limits(route_limit=1))
        self.assertEqual((result.status, result.spent, result.memory), ("route_limit", 0, None))

    def test_no_field_can_fill_two_inputs_implicitly(self):
        _, gaps = synthesize(self.fields, [op("combine", ("input", "input"), "x")], {"x": slot("x")})
        self.assertEqual(gaps[0].reason, "distinct_inputs")

    def test_too_few_distinct_inputs_are_detected_before_expansion(self):
        fields = {str(i): slot("input") for i in range(10)}
        rules, gaps = synthesize(fields, [op("many", ("input",)*11, "x")],
                                 {"x": slot("x")}, max_rules=1)
        self.assertEqual((rules, gaps[0].reason), ((), "distinct_inputs"))

    def test_matching_raw_type_does_not_mask_missing_premise(self):
        _, gaps = synthesize({"a": slot("desired")}, [self.ops[1]], {"goal": slot("desired")})
        self.assertEqual((gaps[0].field, gaps[0].reason), (slot("middle"), "missing_field"))
        _, gaps = synthesize(self.fields, self.ops, {"goal": slot("unregistered")})
        self.assertEqual(gaps[0].reason, "no_operator")

    def test_shared_intermediate_has_one_definition(self):
        self.ops.append(op("alternative", ("middle",), "desired"))
        app = self.program()
        plan = app.plan(task("goal"))
        self.assertEqual((len(plan.routes), len(app.rules)), (2, 3))
        r = app.run(task("goal"), {"a": 1, "b": 2})
        self.assertEqual(r.audit[0].status, "shared_sources")
        self.assertEqual(r.spent, 2)

    def test_named_confirmation_also_gates_the_nested_expression(self):
        fields = {k: slot("input") for k in "ab"}
        app = Lantern.from_types(self.axes[:2], fields,
                                 [op("prep", ("input",), "middle"), self.ops[1]],
                                 {"u": slot("middle"), "w": slot("desired")}, version="v")
        t = Task("subject", ("u", "w"), confirm=("u",))
        facts = {"a": 1, "b": 1}
        cached = app.run(task("w"), facts).memory
        for memory in (None, cached):
            r = app.run(t, facts, memory=memory)
            self.assertEqual((r.status, r.answers, r.memory), ("needs_confirmation", {}, None))
            self.assertEqual(r.audit[1].status, "awaiting_confirmation")
        r = app.run(t, reader=lambda _, axis: supplied(1, axis.key))
        self.assertEqual((r.status, r.answers), ("resolved", {"u": 1, "w": 1}))


class PlanningTests(TestCase):
    def test_preference_cannot_outrank_a_feasible_budget_or_skip_joint_costs(self):
        axes = [Axis("a", "a"), Axis("b", "b", 2)]
        rules = [rule(g, f, key=g+f) for g in "uvwxy" for f in "ab"]
        with self.assertRaises(ValueError):
            Lantern(axes, rules, version="v", preferred_axes=("removed",))
        app = Lantern(axes, rules, version="v", preferred_axes=("b",))
        for limit in (24, 64):  # Greedy and exhaustive joint schedules.
            for budget, expected in ((1, "a"), (2, "b")):
                result = app.run(task(*"uvwxy"), reader=lambda _, axis: supplied(1, axis.key),
                                 limits=Limits(route_limit=limit, read_budget=budget, review="available"))
                self.assertEqual(result.status, "resolved")
                self.assertEqual(tuple(result.cycles[0].observed), (expected,))
                self.assertEqual(result.cycles[0].request_cost, budget)
                self.assertEqual(result.spent, budget)
                self.assertFalse(result.cycles[0].request_optimal)

    def test_bounded_path_selection_is_explicit(self):
        axes = [Axis(k, k) for k in "ab"]
        rules = [rule(g, f, key=g+f) for g in "uvwxy" for f in "ab"]
        app = Lantern(axes, rules, version="v")
        # Ten rule expansions fit. The 32 joint choices exceed this limit.
        r = app.run(task(*"uvwxy"), {"a": 1, "b": 1}, limits=Limits(route_limit=24))
        self.assertEqual(r.status, "resolved")
        self.assertFalse(r.cycles[0].request_optimal)
        self.assertEqual(r.spent, 2)

    def test_absent_provider_costs_nothing(self):
        app = engine(rule("x", "a", key="p"), rule("x", "b", key="q"))
        limits = Limits(read_budget=1, rounds=1)
        result = app.run(task("x"), {"a": 4}, limits=limits)
        self.assertEqual((result.status, result.spent), ("resolved", 1))
        self.assertEqual(result.audit[0].paths[1].status, "unavailable")

    def test_joint_plan_charges_shared_fields_only_once(self):
        app = Lantern([Axis("a", "a", 2), Axis("b", "b", 2), Axis("c", "c", 3)],
                      [rule("u", "a", key="ua"), rule("u", "c", key="uc"),
                       rule("v", "b", key="vb"), rule("v", "c", key="vc")], version="v")
        seen = []

        def get(_, axis):
            seen.append(axis.key)
            return supplied(2, axis.key)

        result = app.run(task("u", "v"), reader=get, limits=Limits(read_budget=3, review="available"))
        self.assertEqual((seen, result.spent, result.answers), (["c"], 3, {"u": 2, "v": 2}))
        first = result.cycles[0]
        self.assertEqual((first.request_cost, first.request_optimal), (3, True))
        self.assertEqual(len(first.requested), 2)

    def test_missing_observation_blocks_only_dependent_route(self):
        app = Lantern([Axis("a", "a"), Axis("b", "b"), Axis("c", "c", 4)],
                      [rule("x", "a", "b", key="ab"), rule("x", "c", key="c")], version="v")
        seen = []

        def read(_, axis):
            seen.append(axis.key)
            return Observation("unknown") if axis.key == "a" else supplied(3, "s")

        r = app.run(task("x"), reader=read)
        self.assertEqual(seen, ["a", "c"])
        self.assertEqual((r.spent, r.status, r.answers), (5, "resolved", {"x": 3}))
        self.assertEqual(r.audit[0].paths[0].status, "unavailable")
        self.assertEqual(r.audit[0].paths[0].missing, ("a", "b"))

    def test_rejected_hypothesis_triggers_alternative(self):
        app = engine(rule("x", "a", key="first", verify=lambda *_: False),
                     rule("x", "b", key="second"))
        result = app.run(task("x"), {"a": 4, "b": 3}, limits=Limits(review="available"))
        self.assertEqual(result.answers["x"], 3)
        self.assertEqual([c.requested[0].observations for c in result.cycles], [("a",), ("b",)])
        self.assertEqual(result.audit[0].paths[0].blocked, ("first",))
        self.assertEqual(result.cycles[0].selection.keys, ())

    def test_refuses_early_resolution_on_unread_competitor(self):
        app = engine(rule("x", "a", key="p"), rule("x", "b", key="q"))
        r = app.run(task("x"), {"a": 1, "b": 2}, limits=Limits(read_budget=1))
        self.assertEqual((r.status, r.needs), ("read_limit", ("b",)))
        self.assertFalse(r.answers)
        self.assertIsNone(r.memory)
        self.assertEqual(app.run(task("x"), {"a": 1, "b": 2},
                                 limits=Limits(review="available")).status, "conflict")

    def test_cycles_do_not_self_support(self):
        app = engine(rule("x", "a", key="start"), rule("y", "x"), rule("x", "y", key="loop"))
        plan = app.plan(task("x"))
        self.assertEqual(len(plan.routes), 1)
        self.assertEqual(plan.routes[0].rules, ("start",))
        self.assertEqual(app.run(task("x"), {"a": 1}).audit[0].status, "one_path")


class ReviewTests(TestCase):
    def setUp(self):
        self.app = engine(rule("x", "a", key="p"), rule("x", "b", key="q"))
        self.confirm = Task("subject", ("x",), confirm=("x",))

    def test_separate_routes_need_separate_sources(self):
        one = self.app.run(self.confirm, reader=lambda *_: supplied(2, "same"))
        self.assertEqual(one.audit[0].status, "shared_sources")
        self.assertEqual((one.status, one.answers, one.memory), ("needs_confirmation", {}, None))
        two = self.app.run(self.confirm, reader=lambda _, a: supplied(2, a.key))
        self.assertEqual((two.status, two.answers), ("resolved", {"x": 2}))
        self.assertEqual(two.audit[0].disjoint, (0, 1))
        self.assertEqual(two.audit[0].status, "disjoint_sources")

    def test_overlapping_sets_of_sources_do_not_corroborate_each_other(self):
        app = engine(rule("x", "a", "c", key="p"), rule("x", "b", "c", key="q"))
        result = app.run(self.confirm, reader=lambda _, a: supplied(2, a.key))
        self.assertEqual(result.audit[0].status, "shared_sources")
        self.assertEqual(result.status, "needs_confirmation")
        self.assertEqual(result.spent, 3)

    def test_confirmation_refreshes_only_the_relevant_sources(self):
        old = self.app.run(task("x", "c"), {"a": 2, "b": 2, "c": 8}).memory
        t = Task("subject", ("x", "c"), confirm=("x",))
        seen = []

        def fresh(_, a):
            seen.append(a.key)
            return supplied(2, a.key)

        result = self.app.run(t, memory=old, reader=fresh, limits=Limits(review="available"))
        self.assertEqual(seen, ["a", "b"])
        self.assertEqual(result.answers, {"x": 2, "c": 8})
        self.assertEqual(result.audit[1].status, "from_memory")
        with self.assertRaises(ValueError):
            replace(t, confirm=("other",))

    def test_unconfirmed_value_cannot_be_used_by_a_downstream_rule(self):
        app = engine(*self.app.rules.values(), rule("y", "x", derive=self.fail))
        t = Task("subject", ("x", "y"), confirm=("x",))
        r = app.run(t, {"a": 3, "b": 3})
        self.assertEqual((r.status, r.answers), ("needs_confirmation", {}))
        self.assertEqual(r.audit[1].status, "awaiting_confirmation")

    def test_unresolved_confirmation_survives_other_work(self):
        app = engine(rule("x", "a"), rule("d", "b"), rule("e", "d"), rule("f", "e"))
        t = Task("subject", ("x", "f"), confirm=("x",))
        r = app.run(t, {"a": 3, "b": 2})
        self.assertEqual((r.status, r.answers, r.memory), ("needs_confirmation", {"f": 2}, None))

    def test_two_fresh_sources_unlock_the_downstream_rule(self):
        app = engine(*self.app.rules.values(), rule("y", "x"))
        old = app.run(task("x", "y"), {"a": 2, "b": 2}).memory
        t = Task("subject", ("x", "y"), confirm=("x",))
        partial = app.run(t, memory=old, reader=lambda *_: supplied(2, "same"))
        self.assertFalse(partial.answers)
        r = app.run(t, memory=old, reader=lambda _, axis: supplied(2, axis.key))
        self.assertEqual(r.answers, {"x": 2, "y": 2})
        self.assertEqual(r.cycles[-1].intersections, ("y",))

    def test_circular_corroboration_cannot_unlock_two_provisional_claims(self):
        app = engine(rule("x", "a"), rule("y", "b"),
                     rule("x", "y", key="y_to_x"), rule("y", "x", key="x_to_y"))
        t = Task("subject", ("x", "y"), confirm=("x", "y"))
        r = app.run(t, reader=lambda _, axis: supplied(2, axis.key))
        self.assertEqual(r.status, "needs_confirmation")
        self.assertFalse(r.answers)
        self.assertFalse(any(a.disjoint for a in r.audit))

    def test_new_material_challenges_cached_conclusion(self):
        old = self.app.run(task("x"), {"a": 2, "b": 2}).memory
        same = self.app.run(task("x"), memory=old, reader=self.fail)
        self.assertEqual((same.spent, same.audit[0].status), (0, "from_memory"))
        different = self.app.run(task("x"), {"a": 4}, memory=old)
        self.assertEqual((different.status, different.memory), ("conflict", None))

    def test_ai_omission_cannot_hide_a_contradiction(self):
        app = engine(rule("x", "a", key="p"), rule("x", "a", key="q", derive=lambda v: 0,
                                                        verify=lambda *_: True))
        r = app.run(task("x"), {"a": 1}, proposer=lambda *_: (Proposal("p", "q", "p", "r"),))
        self.assertEqual(r.status, "conflict")
        self.assertEqual(r.cycles[0].cross_checks, ("q",))
        self.assertEqual(r.audit[0].status, "conflict")

    def test_later_omission_cannot_bypass_the_check_budget(self):
        def propose(_, ready, values):
            return (Proposal("p", "q", "p", "r"),) if "a" in values else ()
        r = self.app.run(task("x"), {"a": 1, "b": 2}, proposer=propose)
        self.assertEqual(r.status, "conflict")
        self.assertEqual(r.cycles[1].cross_checks, ("q",))
        cut = self.app.run(task("x"), {"a": 1, "b": 2}, proposer=propose, limits=Limits(checks=1))
        self.assertEqual((cut.status, cut.memory), ("check_limit", None))
