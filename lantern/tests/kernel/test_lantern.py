from itertools import product
from unittest import TestCase

from lantern.examples.adapter import read_text
from lantern.core import Axis, Case, Space
from lantern.examples.demo import evaluate, fixed_best, market


class PlanningTests(TestCase):
    def setUp(self):
        self.axes, self.rows = market()
        self.space = Space(self.axes, self.rows)

    def test_context_can_be_useless_alone(self):
        self.assertEqual(self.space.decide({}, 1).risk_after, .25)
        self.assertEqual(self.space.decide({}, 2).next_axis.key, "issuer")
        for issuer, key in (("面馆", "shop"), ("商户联盟", "guild")):
            d = self.space.decide(dict(issuer=issuer), 1)
            self.assertEqual((d.risk_now, d.next_axis.key, d.risk_after), (.5, key, 0))

    def test_full_enumeration(self):
        for b, fixed, adaptive in [(0, 8, 8), (1, 12, 12), (2, 12, 16), (3, 16, 16)]:
            self.assertEqual(fixed_best(self.axes, self.rows, b)[0], fixed)
            self.assertEqual(evaluate(self.space, self.rows, b)[0], adaptive)
        self.assertEqual(evaluate(self.space, self.rows, 2, horizon=1)[0], 12)
        for rule in ("只看面馆", "双方都要"):
            axes, cases = market(rule)
            self.assertEqual(fixed_best(axes, cases, 2)[0], 16)
            self.assertEqual(evaluate(Space(axes, cases), cases, 2)[0], 16)

    def test_blind_spots(self):
        hidden = Space(*market(expiry=True))
        self.assertEqual(len(list(hidden.collisions())), 8)
        self.assertEqual(sum(c.minimum_errors for c in hidden.collisions()), 8)
        self.assertEqual(hidden.decide({}, 100).risk_after, .25)
        repaired = Space(*market(expiry=True, visible=True))
        self.assertEqual(list(repaired.collisions()), [])
        self.assertEqual(repaired.decide({}, 3).risk_after, 0)

    def test_budget_and_missing(self):
        d, answers = self.space.run(lambda _: None, 3)
        self.assertFalse(d.conclusion)
        self.assertEqual(d.risk_now, .5)
        self.assertLessEqual(len(answers), 3)
        self.assertTrue(all(v is None for v in answers.values()))
        self.assertEqual(self.space.decide({}, 0).status, "budget")
        self.assertEqual(self.space.decide({"issuer": "其他"}, 1).status, "outside")
        with self.assertRaises(KeyError):
            self.space.decide({"bogus": "其他"}, 1)

    def test_duplicate_observations_and_conflicts(self):
        axes = [Axis("a", "原问"), Axis("b", "重复问")]
        s = Space(axes, [Case(dict(a="1", b="1"), "是", 3),
                         Case(dict(a="1", b="1"), "否"),
                         Case(dict(a="0", b="0"), "否", 2)])
        self.assertEqual(s.decide({"a": "1"}, 2).risk_now, .25)
        self.assertEqual(s.decide({"a": "1", "b": "1"}, 1).risk_now, .25)
        self.assertEqual(s.decide({"a": "1", "b": "0"}, 1).status, "conflict")
        self.assertIsNone(s.decide({"a": "1"}, 2).conclusion)

    def test_cost_and_early_stop(self):
        axes = [Axis("a", "高成本", 4), Axis("b", "低成本", 2)]
        s = Space(axes, [Case(dict(a=x, b=x), x) for x in "01"])
        self.assertEqual(s.decide({}, 1).status, "budget")
        self.assertEqual(s.decide({}, 5).next_axis.key, "b")
        d, a = s.run(lambda _: "0", 10)
        self.assertEqual((d.conclusion, a), ("0", {"b": "0"}))

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            Space([self.axes[0]] * 2, self.rows)
        with self.assertRaises(ValueError):
            Space(self.axes, [Case(dict(), "x")])
        with self.assertRaises(ValueError):
            self.space.decide({}, -1)
        with self.assertRaises(ValueError):
            self.space.decide({}, 1, horizon=0)

    def test_every_three_bit_rule(self):
        # All 256 binary labelings, including XOR, redundant and constant rules.
        axes = tuple(Axis(k, k) for k in "abc")
        points = [dict(zip("abc", p)) for p in product("01", repeat=3)]
        for labels in product("01", repeat=8):
            rows = [Case(p, y) for p, y in zip(points, labels)]
            space = Space(axes, rows)
            for b in range(4):
                plan = space.decide({}, b)
                correct, _, cost = evaluate(space, rows, b)
                self.assertEqual(plan.risk_after, 1 - correct / 8)
                self.assertEqual(plan.expected_cost, cost / 8)
                self.assertLessEqual(cost, 8 * b)
                self.assertGreaterEqual(correct, fixed_best(axes, rows, b)[0])


class AdapterTests(TestCase):
    def setUp(self):
        self.space = Space(*market())

    def test_observe_only_asked_axes(self):
        source = "指定面馆，面馆不能结算。"
        def call(q):
            self.assertNotIn("label", q)
            self.assertEqual(q["source"], source)
            v = {"issuer": "面馆", "shop": "不能"}[q["axis"]]
            return dict(axis=q["axis"], status="known", value=v, quote=source)
        r = read_text(self.space, source, call, 2)
        self.assertEqual(r.decision.conclusion, "不收")
        self.assertEqual(r.spent, 2)
        self.assertEqual([x["axis"] for x in r.evidence], ["issuer", "shop"])

    def test_unsubstantiated_or_unknown(self):
        def ungrounded(q):
            return dict(axis=q["axis"], status="known", value="面馆", quote="杜撰")
        with self.assertRaises(ValueError):
            read_text(self.space, "没有说明", ungrounded, 2)
        def unknown(q):
            return dict(axis=q["axis"], status="unknown", value=None, quote=None)
        r = read_text(self.space, "", unknown, 2)
        self.assertIsNone(r.decision.conclusion)
        self.assertEqual(r.spent, 2)
        self.assertEqual(r.decision.risk_now, .5)

    def test_outside_stops(self):
        def outside(q):
            return dict(axis=q["axis"], status="outside", value=None, quote="第三方")
        r = read_text(self.space, "由第三方结算", outside, 2)
        self.assertEqual(r.decision.status, "outside")
        self.assertIsNone(r.decision.conclusion)
        self.assertEqual(r.spent, 1)
