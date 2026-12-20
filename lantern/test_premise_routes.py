"""Premise removal must respect confirmation gates across aliases and folding."""

from dataclasses import replace
from unittest import TestCase

from .framework import Premise, Task
from .test_framework import BASIS, engine, rule, task
from .test_inquiry import supplied


def step(output, *inputs, key=None, basis="other", expression=None):
    return replace(rule(output, *inputs, key=key), expression=expression,
                   principle=replace(BASIS, key=basis))


def read(_, axis):
    return supplied(1, axis.key)


class PremiseRouteTests(TestCase):
    def setUp(self):
        self.spec = Premise("p", "按整箱换算", uses=("pack",), bypasses=("other",))
        self.origins = {k: (k,) for k in "abc"}

    def test_inner_steps_keep_their_original_premises_after_folding(self):
        for basis, relation, status in (("pack", "uses", "unsupported"),
                                        ("other", "bypasses", "satisfied"),
                                        ("unregistered", "unknown", "unknown")):
            with self.subTest(basis=basis):
                app = engine(step("u", "a", key="first", basis=basis),
                             step("x", "u", key="last"), keys=("a",))
                short = app.simplify(task("x"), reader=read)
                self.assertEqual(short.plan.folded, ("u",))
                report = short.diagnose(self.spec, origins={"a": ("a",)})
                for snapshot in (report.before, report.after):
                    finding = snapshot["x"]
                    path, = finding.paths
                    self.assertEqual(path.rules, ("first", "last"))
                    self.assertEqual((path.relation, finding.status), (relation, status))

    def test_an_unconfirmed_input_blocks_only_its_dependants(self):
        app = engine(step("x", "a", key="xa", basis="pack"), step("x", "b", key="xb"),
                     step("y", "x", key="yx"), step("y", "c", key="yc"))
        short = app.simplify(Task("s", ("x", "y"), confirm=("x",)), reader=read)
        report = short.diagnose(self.spec, origins=self.origins)
        # xb can still produce x but cannot unlock yx on its own. Only yc
        # avoids the gate, and the normal reduction has discarded that path.
        self.assertEqual(report.before["x"].status, "unconfirmed")
        y = report.before["y"]
        self.assertEqual([y.paths[i].rules for i in y.surviving], [("yc",)])
        self.assertEqual(y.status, "satisfied")
        self.assertIn("yc", short.plan.dormant_rules)
        self.assertEqual(report.after["y"].status, "unsupported")
        self.assertEqual(report.after["y"].surviving, ())

    def test_confirmation_propagates_through_two_gates_in_reverse_goal_order(self):
        t = Task("s", ("z", "y", "x"), confirm=("y", "x"))
        for basis in ("other", "pack"):
            with self.subTest(basis=basis):
                app = engine(step("x", "a", key="xa", basis=basis), step("x", "b", key="xb"),
                             step("y", "x", key="yx"), step("y", "c", key="yc"), step("z", "y"))
                report = app.simplify(t, reader=read).diagnose(self.spec, origins=self.origins)
                if basis == "other":
                    for snapshot in (report.before, report.after):
                        self.assertTrue(all(snapshot[g].status == "satisfied" for g in t.goals))
                else:
                    self.assertEqual(report.before["x"].status, "unconfirmed")
                    self.assertEqual(report.before["y"].status, "unconfirmed")
                    self.assertEqual(report.before["z"].status, "unsupported")
                    self.assertEqual(report.after["z"].surviving, ())

    def test_an_alias_stays_gated_even_when_its_defining_target_rule_is_dormant(self):
        app = engine(step("x", "a", key="xa", basis="pack"),
                     step("x", "b", key="xb", basis="pack"),
                     step("x", "c", "d", key="xc", expression="both"),
                     step("z", "c", "d", expression="both"), step("y", "z"),
                     keys=tuple("abcd"))

        def shared(_, axis):
            return supplied(2 if axis.key in "ab" else 1, "left" if axis.key in "ac" else "right")

        short = app.simplify(Task("s", ("x", "y"), confirm=("x",)), reader=shared)
        self.assertIn("xc", short.plan.dormant_rules)
        self.assertNotIn("z", short.plan.folded)
        report = short.diagnose(self.spec, origins={"left": ("L",), "right": ("R",)})
        self.assertEqual(report.before["x"].status, "unconfirmed")
        self.assertEqual(report.after["x"].status, "unsupported")
        for snapshot in (report.before, report.after):
            self.assertEqual(snapshot["y"].paths[0].rules, ("z", "y"))
            self.assertEqual(snapshot["y"].status, "unsupported")
            self.assertEqual(snapshot["y"].surviving, ())

    def test_two_documents_with_one_origin_do_not_unlock_a_dependent_goal(self):
        app = engine(step("x", "a", key="xa"), step("x", "b", key="xb"), step("y", "x"),
                     keys=("a", "b"))
        short = app.simplify(Task("s", ("x", "y"), confirm=("x",)), reader=read)
        report = short.diagnose(self.spec, origins={"a": ("one",), "b": ("one",)})
        for snapshot in (report.before, report.after):
            self.assertEqual(snapshot["x"].status, "unconfirmed")
            self.assertEqual(snapshot["y"].surviving, ())
            self.assertEqual(snapshot["y"].status, "unsupported")
