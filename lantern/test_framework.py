"""Contract tests for the framework. No datasets, providers or network calls."""

from dataclasses import replace
from itertools import combinations
import json
from unittest import TestCase

from .framework import (Axis, Field, Lantern, Limits, Memory, ModelProposer, Observation,
                        Operator, Principle, Rule, Schema, Task, TextReader, compose, schema_rules)
from .framework.retention import select


BASIS = Principle("unit", "测试约定", "只检查回调约定", "同一对象",
                  "结果符合测试约定", "回调返回拒绝", "test_framework.py")


def rule(output, *inputs, key=None, derive=None, verify=None):
    return Rule(key or output, inputs, output, output, BASIS,
                derive or (lambda v: sum(v.values())), verify or (lambda v, y: y == sum(v.values())))


def engine(*rules, keys=("a", "b", "c")):
    return Lantern([Axis(k, k) for k in keys], rules, version="v1")


def task(*goals):
    return Task("subject", goals)


class FrameworkTests(TestCase):
    def test_planning_is_static_and_slices_irrelevant_branches(self):
        app = engine(rule("d", "a", "b", derive=self.fail), rule("e", "d"), rule("f", "c"))
        plan = app.plan(task("e"))
        self.assertEqual([a.key for a in plan.observations], ["a", "b"])
        self.assertEqual([[s.rule for s in layer] for layer in plan.layers], [["d"], ["e"]])
        self.assertEqual(json.loads(json.dumps(plan.to_dict()))["layers"][0][0]["principle"]["key"], "unit")

    def test_two_cycles_protect_a_premise_and_skip_unrelated_input(self):
        app = engine(rule("d", "a"), rule("e", "d", "b"))
        result = app.run(task("e"), {"a": 2, "b": 3}, reader=self.fail)
        self.assertEqual((result.status, result.answers, result.spent), ("resolved", {"e": 5}, 2))
        first, second = result.cycles
        self.assertEqual(first.intersections, ("d",))
        self.assertEqual(set(first.restored), {"b", "d"})
        self.assertEqual(second.intersections, ("e",))
        self.assertFalse(second.observed)
        self.assertEqual(result.memory.values, {"e": 5})
        self.assertNotIn("observed", result.memory.to_dict())
        self.assertEqual(result.to_dict()["cycles"][0]["reviews"][0]["inputs"], ["a"])

    def test_rebuild_two_outputs_from_one_value_and_change_goal(self):
        app = engine(rule("u", "a"), rule("v", "a"), rule("w", "u", "b"))
        r = app.run(task("u", "v"), {"a": 3, "b": 5})
        self.assertEqual(r.memory.values, {"a": 3})
        self.assertEqual(r.memory.recipes, ("u", "v"))
        saved = Memory(**json.loads(json.dumps(r.memory.to_dict())))
        self.assertEqual(app.run(task("v"), memory=saved, reader=self.fail).spent, 0)
        open_run = app.run(task("w"), memory=saved)
        self.assertEqual((open_run.status, open_run.needs), ("needs_evidence", ("b",)))
        answer = app.run(task("w"), memory=open_run.memory, facts={"b": 5})
        self.assertEqual((answer.answers["w"], answer.spent), (8, 1))

    def test_discarded_evidence_is_not_resurrected(self):
        app = engine(rule("sum", "a", "b"))
        r = app.run(task("sum"), {"a": 4, "b": 6})
        self.assertEqual(r.memory.values, {"sum": 10})
        missing = app.run(task("a"), memory=r.memory)
        self.assertFalse(missing.answers)
        self.assertEqual(missing.needs, ("a",))
        self.assertEqual(r.cycles[0].observed["a"].value, 4)

    def test_optional_loss_capacity_and_hard_requirement(self):
        app = engine()
        t = Task("x", ("a", "b"), weights={"b": 3})
        data = {"a": 1, "b": 2}
        for budget in (Limits(capacity=1), Limits(loss=1)):
            r = app.run(t, data, limits=budget)
            self.assertEqual(r.answers, data)
            self.assertEqual(r.memory.values, {"b": 2})
            self.assertEqual(r.cycles[-1].selection.missing, ("a",))
        r = app.run(replace(t, protected=("a",)), data, limits=Limits(capacity=1))
        self.assertEqual(r.memory.values, {"a": 1})
        r = app.run(replace(t, protected=t.goals), data, limits=Limits(capacity=1))
        self.assertEqual(r.status, "capacity")
        self.assertIsNone(r.memory)
        cut = app.run(t, data, limits=Limits(search_limit=1))
        self.assertFalse(cut.cycles[-1].selection.optimal)
        self.assertEqual(cut.memory.values, data)

    def test_unknown_rejected_and_unverified_cannot_fuel_a_new_join(self):
        for verdict, status in ((False, "rejected"), (None, "unverified")):
            app = engine(rule("d", "a", verify=lambda *_: verdict), rule("e", "d", derive=self.fail))
            result = app.run(task("e"), {"a": 4})
            self.assertEqual(result.status, "no_candidate")
            self.assertEqual(result.cycles[0].reviews[0].status, status)
            self.assertFalse(result.answers)
        blocked = replace(rule("d", "a", derive=self.fail), applies=lambda _: False)
        self.assertEqual(engine(blocked).run(task("d"), {"a": 1}).cycles[0].reviews[0].status,
                         "inapplicable")
        result = engine(rule("d", "a")).run(task("d"), reader=lambda *_: Observation("unknown"))
        self.assertEqual((result.spent, result.needs), (1, ("a",)))

    def test_versions_fail_closed(self):
        app = engine(rule("z", "a"))
        memory = app.run(task("a"), {"a": 1}).memory
        for bad in (replace(memory, revision="new"), replace(memory, subject="other"),
                    replace(memory, version="other"), replace(memory, recipes=("bad",))):
            with self.assertRaises(ValueError):
                app.run(task("z"), memory=bad)
        with self.assertRaises(ValueError):
            app.run(task("a"), {"a": True}, memory=memory)

    def test_no_vote_on_disagreement_and_no_circular_proof(self):
        with self.assertRaises(ValueError):
            engine(rule("x", "y"), rule("y", "x"))
        app = engine(rule("x", "a", key="p"), rule("x", "b", key="q"))
        r = app.run(task("x"), {"a": 1, "b": 2})
        self.assertEqual((r.status, r.conflict), ("conflict", ("x",)))
        self.assertFalse(r.answers)
        self.assertIsNone(r.memory)
        self.assertEqual(app.run(task("x"), {"a": 1, "b": 1}).status, "resolved")

    def test_budget_stops_and_resumable_intermediate(self):
        app = engine(rule("d", "a", "b"), rule("e", "d"))
        data = {"a": 2, "b": 3}
        r = app.run(task("e"), data, limits=Limits(rounds=1))
        self.assertEqual((r.status, r.memory.values), ("round_limit", {"d": 5}))
        self.assertEqual(app.run(task("e"), memory=r.memory, reader=self.fail).answers, {"e": 5})
        r = app.run(task("e"), data, limits=Limits(read_budget=1))
        self.assertEqual((r.status, r.spent, r.needs), ("read_limit", 1, ("b",)))
        self.assertEqual(app.run(task("e"), data, limits=Limits(checks=1)).status, "check_limit")

    def test_replay_rechecks_accepted_derivations(self):
        factors = [1]
        app = engine(rule("d", "a", derive=lambda v: v["a"]*factors[0]), rule("e", "a"))
        saved = app.run(task("d", "e"), {"a": 3}).memory
        factors[0] = 2
        with self.assertRaises(ValueError):
            app.reopen(task("d"), saved)

    def test_round_limit_cannot_hide_a_conflicting_route(self):
        app = engine(rule("x", "a", key="early"), rule("d", "b"), rule("x", "d", key="late"))
        values = {"a": 1, "b": 2}
        first = app.run(task("x"), values, limits=Limits(rounds=1))
        self.assertEqual(first.status, "round_limit")
        self.assertFalse(first.answers)
        self.assertIsNone(first.memory)
        self.assertEqual(app.run(task("x"), values).status, "conflict")

    def test_retained_dimension_count_matches_all_subsets(self):
        # Cross-check arbitrary retention policies against a direct expression
        # for each target, independent of the framework's graph search.
        rules = [rule("d", "a"), rule("e", "a"), rule("f", "d", "b"), rule("g", "c")]
        values = dict.fromkeys("abcdefg", 1)
        weights = {"d": 1, "e": 3, "f": 2, "g": 1}
        for cap in range(5):
            for protected in ((), ("f",), ("e", "g")):
                choices = []
                for size in range(cap+1):
                    for keys in combinations(values, size):
                        d = "d" in keys or "a" in keys
                        answers = {"d": d, "e": "e" in keys or "a" in keys,
                                   "f": "f" in keys or (d and "b" in keys),
                                   "g": "g" in keys or "c" in keys}
                        if all(answers[k] for k in protected):
                            choices.append((size, sum(weights[k] for k, ok in answers.items() if ok)))
                for loss in range(4):
                    limits = Limits(capacity=cap, loss=loss)
                    chosen = select(values, rules, weights, protected, limits)
                    self.assertTrue(chosen.optimal)
                    if not choices:
                        self.assertTrue(set(protected).intersection(chosen.missing))
                        continue
                    peak = max(score for _, score in choices)
                    minimum = min(n for n, score in choices if score >= peak-loss)
                    self.assertEqual(len(chosen.keys), minimum)
                    self.assertEqual(chosen.score, max(s for n, s in choices if n == minimum))
                    self.assertFalse(set(protected).intersection(chosen.missing))


class InterfaceTests(TestCase):
    def test_generation_is_limited_by_role_unit_scope_and_depth(self):
        typ = ("input", "one")
        mix = ("mixed", "one")
        ops = (Operator("combine", (typ, typ), mix, "combine", BASIS, sum, lambda a, y: sum(a) == y),
               Operator("next", (mix,), ("done", "one"), "next", BASIS, sum,
                        lambda a, y: sum(a) == y))
        fields = {k: Field("one", "input", "entity") for k in ("a", "b")}
        fields["c"] = Field("other", "input", "entity")
        fields["d"] = Field("one", "input", "other")
        forms = compose(fields, ops, depth=2)
        self.assertEqual(len(forms), 4)
        self.assertEqual(len(compose(fields, ops, depth=1)), 2)
        app = engine(*forms, keys=fields)
        goal = "next(combine(a,b))"
        self.assertEqual(app.run(task(goal), {"a": 3, "b": 4}).answers[goal], 7)
        with self.assertRaises(ValueError):
            compose(fields, ops, max_rules=1)

    def test_existing_schema_grammar_is_available_without_training(self):
        fields = {"a": Field("mm", "longitudinal", "x"), "b": Field("mm", "transverse", "x")}
        s = Schema("goal", "test_framework.py", fields, {"shape": "test"})
        app = engine(*schema_rules(s, lambda h, v, y: h.op == "ratio" and y*v["b"] == v["a"]))
        self.assertEqual(app.run(task("ratio(a,b)"), {"a": 8, "b": 2}).answers["ratio(a,b)"], 4)
        self.assertFalse(schema_rules(replace(s, links={}), self.fail))

    def test_structured_model_boundary_and_quote(self):
        calls = []
        def call(request):
            calls.append(request["operation"])
            if request["operation"] == "observe":
                return dict(axis="a", status="known", value="3", quote="a=3", source="id")
            self.assertEqual(request["values"], {"a": 3})
            self.assertNotIn("documents", request)
            return {"proposals": [dict(rule="d", question="q", prediction="p", refutation="r")]}
        t = task("d")
        reader = TextReader(t, {"id": "a=3"}, call, parsers={"a": int})
        result = engine(rule("d", "a")).run(t, reader=reader, proposer=ModelProposer(call))
        self.assertEqual(calls, ["observe", "propose"])
        self.assertEqual(result.answers["d"], 3)
        self.assertEqual(result.cycles[0].observed["a"].quote, "a=3")
        with self.assertRaises(ValueError):
            TextReader(t, {"id": "a=4"}, call)(t, Axis("a", "a"))
        with self.assertRaises(ValueError):
            reader(replace(t, revision="changed"), Axis("a", "a"))

    def test_ai_cannot_invent_rules_or_return_a_verdict(self):
        app = engine(rule("d", "a", derive=self.fail))
        for reply in ({"rule": "unknown"}, {"rule": "d", "accepted": True}):
            proposal = dict(question="q", prediction="p", refutation="r", **reply)
            provider = ModelProposer(lambda _: {"proposals": [proposal]})
            with self.assertRaises(ValueError):
                app.run(task("d"), {"a": 3}, proposer=provider)
        result = app.run(task("d"), {"a": 3}, proposer=ModelProposer(lambda _: {"proposals": []}))
        self.assertEqual(result.status, "no_candidate")

    def test_rank_only_skips_single_choices_and_does_not_bypass_confirmation(self):
        app = engine(rule("d", "a"))
        policy = Limits(proposal_policy="rank")
        out = app.run(task("d"), {"a": 3}, proposer=self.fail, limits=policy)
        self.assertEqual((out.answers, out.cycles[0].cross_checks), ({"d": 3}, ("d",)))
        one = app.run(Task("s", ("d",), confirm=("d",)), {"a": 3}, proposer=self.fail, limits=policy)
        self.assertEqual((one.status, one.answers), ("needs_confirmation", {}))
        with self.assertRaises(ValueError):
            Limits(proposal_policy="ignore")

    def test_no_ranking_keeps_registered_checks_and_invalid_rankings_fail(self):
        app = engine(rule("d", "a", key="p"), rule("d", "a", key="q"))
        policy = Limits(proposal_policy="rank")
        seen = []

        def empty(request):
            seen.append([c["rule"] for c in request["candidates"]])
            return {"proposals": []}

        out = app.run(task("d"), {"a": 3}, proposer=ModelProposer(empty), limits=policy)
        self.assertEqual(seen, [["p", "q"]])
        self.assertEqual(out.cycles[0].cross_checks, ("p", "q"))
        self.assertEqual(out.answers, {"d": 3})
        valid = dict(rule="q", question="q", prediction="p", refutation="r")
        for items in ([valid, valid], [{**valid, "rule": "not-listed"}]):
            with self.assertRaises(ValueError):
                app.run(task("d"), {"a": 3}, limits=policy,
                        proposer=ModelProposer(lambda _: {"proposals": items}))

    def test_ranking_cannot_hide_a_competing_conclusion(self):
        app = engine(rule("d", "a", key="p"),
                     rule("d", "a", key="q", derive=lambda _: 4, verify=lambda *_: True))
        only_q = {"proposals": [dict(rule="q", question="q", prediction="p", refutation="r")]}
        out = app.run(task("d"), {"a": 3}, proposer=ModelProposer(lambda _: only_q),
                      limits=Limits(proposal_policy="rank"))
        self.assertEqual((out.status, out.answers), ("conflict", {}))
        self.assertEqual(out.cycles[0].cross_checks, ("p",))
        self.assertEqual(tuple(p.rule for p in out.cycles[0].proposals), ("q", "p"))
