"""Only grounded, compatible, incomplete proofs can trigger an evidence request."""

from itertools import combinations, product
import json
from unittest import TestCase
from unittest.mock import Mock

from lantern.studies.agnes_experiment import NEW_FORM, Session, evaluate, recorded_observations, supplement
from lantern.framework import Axis, Lantern, Limits, Observation, Task
from lantern.tests.support import bind
from lantern.tests.support import engine, rule, task
from lantern.tests.support import supplied
from lantern.tests.support import coverage


def unknown(*_):
    return Observation("unknown")


class FollowUpTests(TestCase):
    def test_extra_input_cannot_separate_two_paths_with_a_known_shared_original(self):
        app = engine(rule("x", "a"), rule("x", "b", "c", key="other"))
        reader = lambda _, a: unknown() if a.key == "c" else supplied(1, a.key)
        for origin, expected in (("copy", False), ("other", True)):
            query = Task("s", ("x",), confirm=("x",), origins={"a": "copy", "b": origin})
            out = app.evolve(query, reader=reader, strategy="minimal")
            self.assertEqual(bool(out.follow_up), expected)

    def test_missing_trial_recovered_without_changing_the_winner_or_repeating_calls(self):
        session = Session(None, readings=recorded_observations(), max_calls=0)
        row = evaluate(session, "missing", "read_only")
        self.assertEqual((row["stop"], row["retained"], row["path"]), ("axis_limit", ["scan"], (1,)))
        self.assertEqual((row["answers"], row["calls"]), ({"books": 132, "pages": None}, 4))
        plan = row["follow_up"]
        self.assertEqual((plan["trial"], plan["path"], plan["goals"]), (4, [3, 4], ["pages"]))
        question, = plan["questions"]
        self.assertEqual((question["key"], question["status"]), ("rows", "unknown"))
        self.assertIn("每页", question["question"])
        self.assertEqual(row["history"][3][-1], "no_gain")
        self.assertFalse(session.calls)
        for case in ("complete", "conflict"):
            self.assertIsNone(evaluate(session, case, "read_only")["follow_up"])
        for arm in ("read_greedy", "read_joint"):
            self.assertIsNone(evaluate(session, "missing", arm)["follow_up"])

    def test_supplement_sends_only_the_revised_template_once_and_rechecks(self):
        client = Mock(last_total_tokens=23, return_value=dict(
            axis="rows", status="known", value="6", source="form", quote="R17 采用新模板，每页可填 6 行。"))
        result = supplement(Session(client, max_calls=1))
        client.assert_called_once()
        prompt = client.call_args.args[0]
        self.assertEqual(prompt["documents"], {"form": NEW_FORM})
        self.assertEqual(prompt["question"], result["follow_up"]["questions"][0]["question"])
        self.assertEqual((result["before"]["pages"], result["after"]["pages"]), (None, 2))
        self.assertEqual((result["retained"], result["replay"]), (["boxes", "rows"], "reduced"))
        client.return_value["value"] = "4"
        with self.assertRaises(ValueError):
            supplement(Session(client, max_calls=1))

    def test_incompatible_versions_never_pool_questions(self):
        app = coverage({"A": "x", "B": "y"}, "xy")
        for protected, chosen in [((), "B"), (("x",), "A")]:
            goal = Task("s", ("x", "y"), weights={"y": 9}, protected=protected)
            out = app.evolve(goal, reader=unknown, bind=bind, strategy="adaptive", max_new_axes=1)
            plan = out.follow_up
            self.assertEqual(tuple(q.key for q in plan.questions), (chosen,))
            self.assertEqual(out.history[plan.trial].added, (chosen,))
            self.assertTrue(plan.complete)
            self.assertFalse(out.result.answers)
            self.assertEqual(out.comparison.selected, 0)

    def test_abandoned_route_cannot_sacrifice_an_existing_answer(self):
        app = coverage({"A": "x", "B": "y"}, "xy")
        out = app.evolve(task("x", "y"), bind=bind, strategy="adaptive", max_new_axes=1,
                         reader=lambda _, a: supplied(1, "desk") if a.key == "A" else unknown())
        self.assertEqual(out.result.answers, {"x": 1})
        self.assertIsNone(out.follow_up)

    def test_unasked_inputs_are_distinct_from_unknown_values(self):
        app = engine(rule("x", "a", "b"))
        seen = []

        def observe(_, axis):
            seen.append(axis.key)
            return unknown()

        for strategy in ("greedy", "joint", "adaptive"):
            seen.clear()
            out = app.evolve(task("x"), strategy=strategy, reader=observe)
            self.assertEqual(seen, ["a"])
            plan = out.follow_up
            self.assertEqual((plan.path, plan.trial, plan.cost), ((), 0, 2))
            self.assertEqual([(q.key, q.status) for q in plan.questions],
                             [("a", "unknown"), ("b", "unread")])
        out = app.evolve(task("x"), {"a": 5})
        self.assertEqual([q.key for q in out.follow_up.questions], ["b"])

    def test_only_disjoint_proofs_can_lead_to_confirmation(self):
        t = Task("s", ("x",), confirm=("x",))
        one = engine(rule("x", "a"))
        shared = engine(rule("x", "a", "b", key="p"), rule("x", "a", "c", key="q"))
        for app in (one, shared):
            self.assertIsNone(app.evolve(t, reader=unknown).follow_up)
        two = engine(rule("x", "a", "b", key="p"), rule("x", "c", "d", key="q"),
                     keys=tuple("abcd"))
        for source in ("common", "separate"):
            def read(_, item):
                if item.key in ("b", "d"):
                    return unknown()
                return supplied(7, "common" if item.key == "a" else source)

            out = two.evolve(t, reader=read)
            if source == "common":
                self.assertIsNone(out.follow_up)
            else:
                self.assertEqual({q.key for q in out.follow_up.questions}, {"b", "d"})
                self.assertFalse(out.result.answers)

    def test_supported_route_needs_only_the_other_source_and_exports_no_evidence(self):
        app = engine(rule("x", "a", key="p"), rule("x", "b", key="q"))
        known = Observation("known", 981726, "private-source", "private-text")
        out = app.evolve(Task("s", ("x",), confirm=("x",)),
                         reader=lambda _, a: known if a.key == "a" else unknown())
        self.assertEqual([q.key for q in out.follow_up.questions], ["b"])
        self.assertEqual(out.follow_up.goals, ("x",))
        data = json.dumps(out.to_dict())
        self.assertNotIn("private-", data)
        self.assertNotIn("981726", data)

    def test_search_cutoff_is_explicit_and_does_not_change_the_answer_budget(self):
        app = engine(rule("x", "a"), rule("y", "b"))
        out = app.evolve(Task("s", ("x", "y"), protected=("y",)), reader=unknown,
                         limits=Limits(search_limit=1))
        self.assertFalse(out.follow_up.complete)
        self.assertEqual(out.follow_up.goals, ("y",))
        self.assertEqual((out.spent, out.checks), (2, 0))
        limited = app.evolve(task("x", "y"), reader=self.fail, limits=Limits(read_budget=0))
        self.assertEqual(limited.stop, "read_limit")
        self.assertIsNone(limited.follow_up)

    def test_an_immediate_protected_goal_takes_priority_over_a_cheaper_input(self):
        app = Lantern([Axis("a", "a", 1), Axis("b", "b", 5)],
                      (rule("x", "a", "b"), rule("y", "b")), version="two")
        out = app.evolve(Task("s", ("x", "y"), protected=("y",)), reader=unknown)
        self.assertEqual(out.follow_up.goals, ("x", "y"))
        self.assertEqual([q.key for q in out.follow_up.questions], ["b", "a"])
        self.assertEqual(out.follow_up.cost, 6)

    def test_intentional_loss_is_not_treated_as_a_request_for_more_evidence(self):
        app = coverage({"A": "x", "B": "y"}, "xy")
        out = app.evolve(task("x", "y"), bind=bind, strategy="adaptive", answer_loss=1,
                         reader=lambda _, a: supplied(1, "desk") if a.key == "A" else unknown())
        self.assertEqual(out.stop, "within_loss")
        self.assertIsNone(out.follow_up)

    def test_minimal_question_sets_against_all_small_incidence_tables(self):
        costs = {"a": 4, "b": 2, "c": 1}
        axes = [Axis(k, k, price) for k, price in costs.items()]
        subsets = [keys for n in range(1, 4) for keys in combinations(costs, n)]
        for choices in product(subsets, repeat=3):
            options = dict(zip("xyz", choices))
            rules = [rule(g, k, key=g+k) for g, keys in options.items() for k in keys]
            app = Lantern(axes, rules, version="incidence")
            plan = app.evolve(task(*"xyz"), reader=unknown).follow_up
            expected = min((len(keys), sum(costs[k] for k in keys)) for keys in subsets
                           if all(set(keys).intersection(route) for route in choices))
            self.assertTrue(plan.complete)
            self.assertEqual(plan.goals, tuple("xyz"))
            self.assertEqual((len(plan.questions), plan.cost), expected, options)
