from dataclasses import replace
from math import pi
from unittest import TestCase
from unittest.mock import patch

from lantern.discovery import Model, Projection, Record, discover, propose
from lantern.studies.intersection import (FORCE, SHIFT, SIGNS, SYMMETRY_SCHEMA, WORK_SCHEMA,
                           dependence, intersections, run, samples)
from lantern.discrete.reopen import Reopened
from lantern.examples.reader import read_record
from lantern.studies.reserve import FLOWER_SCHEMA, SEED_SCHEMA
from lantern.studies.study import INITIAL, METRIC_SCHEMA, TICKET_SCHEMA, tickets
from lantern.theory import Field, Schema, direction_class, hypotheses


class PrincipleTests(TestCase):
    def test_no_automatic_guess_from_unit_or_name(self):
        with self.assertRaises(ValueError):
            hypotheses({"x": "m", "y": "m"})
        with self.assertRaises(ValueError):
            replace(METRIC_SCHEMA, links={"shape": ""})
        with self.assertRaises(ValueError):
            replace(METRIC_SCHEMA, links={"unregistered": "当成新公式"})
        ungrounded = replace(METRIC_SCHEMA, links={})
        self.assertEqual(hypotheses(ungrounded), ())
        with self.assertRaises(ValueError):
            replace(METRIC_SCHEMA, evidence="  ")

    def test_no_unlicensed_candidate_reaches_measurement(self):
        attempted = set()
        original = Projection.measure
        def spy(p, fields):
            attempted.add((p.op, p.left, p.right))
            return original(p, fields)
        with patch.object(Projection, "measure", spy):
            options = propose(tickets(2022), INITIAL, TICKET_SCHEMA)
        self.assertEqual(len(options), 1)
        self.assertEqual(options[0].basis.principle.key, "deadline")
        self.assertEqual(attempted - {("value", p.left, "") for p in INITIAL},
                         {("before", "到店日", "截止日")})
        with self.assertRaises(ValueError):
            discover(tickets(2022), tickets(2023), TICKET_SCHEMA,
                     INITIAL + (Projection("is", "门店", threshold="北街"),))

    def test_binding_requires_same_scope_and_units(self):
        for modified in (Field("m", "displacement_x", "另一个过程"),
                         Field("cm", "displacement_x", WORK_SCHEMA.fields[FORCE].scope),
                         Field("m", "size", WORK_SCHEMA.fields[FORCE].scope)):
            s = replace(WORK_SCHEMA, fields={**WORK_SCHEMA.fields, SHIFT: modified})
            self.assertFalse(any(h.op == "work" for h in hypotheses(s)))
        self.assertFalse(any(h.op == "work" for h in hypotheses(WORK_SCHEMA, relations=False)))

    def test_shape_is_not_arbitrary_length_division(self):
        pairs = lambda s: {h.key for h in hypotheses(s) if h.right}
        self.assertEqual(pairs(METRIC_SCHEMA), {("ratio", "喙长", "喙深")})
        self.assertEqual(pairs(FLOWER_SCHEMA), {("ratio", "萼片长", "萼片宽"),
                                               ("ratio", "花瓣长", "花瓣宽")})
        self.assertEqual(pairs(SEED_SCHEMA), {("ratio", "粒长", "粒宽"),
                                             ("circularity", "面积", "周长")})
        renamed = replace(FLOWER_SCHEMA, fields={"w": FLOWER_SCHEMA.fields["花瓣宽"],
                                                 "l": FLOWER_SCHEMA.fields["花瓣长"]})
        self.assertEqual(pairs(renamed), {("ratio", "l", "w")})

    def test_scale_invariance_and_invalid_values(self):
        circle = Projection("circularity", "a", "p", .5)
        for k in (.01, 1, 100):
            self.assertAlmostEqual(circle.measure({"a": pi*k*k, "p": 2*pi*k}), 1)
            self.assertAlmostEqual(circle.measure({"a": k*k, "p": 4*k}), pi/4)
        for invalid in ({"a": 3, "p": 0}, {"a": 4, "p": 1}, {"a": -1, "p": 8}, {}):
            self.assertIsNone(circle.read(invalid))

    def test_reopening_cannot_silently_change_theory(self):
        train, dev = tickets(2022), tickets(2023)
        model = Model(train, INITIAL, 3, schema=TICKET_SCHEMA, max_fields=2)
        with self.assertRaises(ValueError):
            Reopened(model, train, dev, replace(TICKET_SCHEMA, goal="另一个任务"))
        with self.assertRaises(ValueError):
            read_record(model, "", replace(TICKET_SCHEMA, links={}), self.fail)


class IntersectionTests(TestCase):
    def test_pairwise_independence_is_not_mutual_independence(self):
        rows = samples("a", (-2, 2), (-3, 3))
        result = dependence(rows)
        self.assertEqual(list(result["pairwise"].values()), [True, True, True])
        self.assertFalse(result["mutual"])
        self.assertEqual(sum(c["observed"] == 0 for c in result["cells"]), 4)
        self.assertTrue(all(c["expected_if_independent"] == .5 for c in result["cells"]))
        # Removing one corner changes the distribution, with the same formula.
        self.assertFalse(any(dependence(rows[:-1])["pairwise"].values()))

    def test_noninformative_singles_need_not_be_pruned(self):
        report = run()
        self.assertTrue(report["contingency"]["empirically_independent"])
        self.assertEqual(report["contingency"]["best_counts"], {"left": 8, "right": 8, "joint": 16})
        scores = report["experiments"]
        self.assertEqual([entry["test"]["correct"] for entry in scores.values()], [8, 16, 16, 16, 8])
        self.assertEqual(scores["单问允许交叉"]["test"]["questions"], 16)
        self.assertEqual(scores["单问允许交叉"]["test"]["fields"], 32)
        self.assertEqual(scores["单问允许交叉"]["added"][0]["op"], "work")
        self.assertAlmostEqual(scores["单问允许交叉"]["added"][0]["threshold"], 0)
        derived = scores["单问仅用坐标对称性"]
        self.assertEqual(derived["added"][0]["op"], "orientation")
        self.assertEqual(derived["test"]["fields"], 32)
        self.assertEqual(derived["test"]["questions"], 16)
        self.assertEqual(report["groups"], {"++": [[1, 1], [-1, -1]], "+-": [[1, -1], [-1, 1]]})
        self.assertTrue(report["control"]["empirically_independent"])
        self.assertEqual(report["control"]["best_counts"], {"left": 16, "right": 16, "joint": 16})
        self.assertGreater(report["control_trials"], 0)
        self.assertIn("orientation", report["control_candidates"])
        self.assertEqual(report["control_new_axes"], 0)
        self.assertEqual(report["control_test"]["correct"], 16)

    def test_orientation_cannot_access_work_or_label_mapping(self):
        self.assertNotIn("work", {h.op for h in hypotheses(SYMMETRY_SCHEMA)})
        with self.assertRaises(ValueError):
            Model([], (Projection("work", FORCE, SHIFT, 0),), 1, schema=SYMMETRY_SCHEMA)
        self.assertEqual(direction_class((-1, 1, -1)), direction_class((1, -1, 1)))
        self.assertIsNone(Projection("orientation", FORCE, SHIFT).read({FORCE: 0, SHIFT: 1}))
        # Relabel both splits. The grouping stays fixed, but the learned answer changes.
        def relabel(rows):
            return [replace(r, label={"正功": "乙", "非正功": "甲"}[r.label]) for r in rows]
        train = relabel(samples("t", (-2, -1, 1, 2), (-1, 1)))
        valid = relabel(samples("v", (-3, -4, 3, 4), (-2, 2)))
        model = discover(train, valid, SYMMETRY_SCHEMA, SIGNS, budget=1).model
        self.assertEqual(model.predict({FORCE: -5, SHIFT: -6}).majority, "乙")
        self.assertEqual(model.predict({FORCE: -5, SHIFT: 6}).majority, "甲")

    def test_no_need_for_a_shared_column_name(self):
        schema = Schema("同一力做功", "测试构造", {
            "u": Field("m", "displacement_x", "小车"),
            "v": Field("N", "constant_force_x", "小车"),
        }, {"work": "一维过程，检验有向功。"})
        h, = hypotheses(schema)
        self.assertEqual(h.key, ("work", "v", "u"))
        p = Projection(*h.key, 0)
        self.assertEqual(p.measure(dict(u=-2, v=-4)), 8)
        self.assertEqual(p.measure(dict(u=2, v=-4)), -8)
        self.assertEqual(p.measure(dict(u=0, v=-4)), 0)
        self.assertIsNone(p.measure(dict(u=-4)))

    def test_unpaired_records_cannot_create_joint_evidence(self):
        rows = samples("a", (-2, 2), (-3, 3))
        for broken in (rows + rows[:1], rows + [Record("x", {FORCE: 1}, "未知")]):
            with self.assertRaises(ValueError):
                intersections(broken, *SIGNS)
