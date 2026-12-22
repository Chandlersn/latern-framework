from datetime import date
from itertools import product
from unittest import TestCase
from unittest.mock import patch

from lantern.core import Axis, Case, Space
from lantern.discovery import Model, Projection, Record, discover, distinguish, propose
from lantern.studies.study import INITIAL, METRIC_SCHEMA, TICKET_SCHEMA, penguin_study, penguins, tickets
from lantern.discrete.reopen import Reopened, read_fields
from lantern.studies.reserve import flower_records, folds, seed_records
from lantern.examples.reader import read_record
from lantern.theory import Field, Schema


class FieldBudgetTests(TestCase):
    def test_extra_only_at_ambiguous_leaf(self):
        train = [Record(str(i), dict(a=x, b=y), "A" if (x, y) == ("1", "1") else "B")
                 for i, (x, y) in enumerate(product("01", repeat=2))]
        model = Model(train, [Projection("value", k) for k in ("a", "b")], 2, max_fields=1)
        # No first acquisition has immediate error reduction under this cap.
        self.assertFalse(model.predict(train[0].fields, reserve=1).trace)
        # With asymmetric sample weights a useful first test exists.
        train += [Record("extra", dict(a="1", b="1"), "A")]
        model = Model(train, model.projections, 2, max_fields=1)
        self.assertEqual(len(model.predict(train[0].fields, reserve=1).trace), 1)
        self.assertEqual(len(model.predict(train[-1].fields, reserve=1).trace), 2)
        self.assertEqual(len(model.predict(train[-1].fields).trace), 1)
        with self.assertRaises(ValueError):
            model.predict(train[1].fields, reserve=-1)

    def test_overlapping_inputs(self):
        axes = [Axis("r", "r", fields=("x", "y")), Axis("s", "s", fields=("y", "z"))]
        space = Space(axes, [Case(dict(r=r, s=s), "A" if r == s else "B")
                             for r, s in product("01", repeat=2)])
        self.assertEqual(space.decide({}, 2, max_fields=1).status, "budget")
        self.assertEqual(space.decide({}, 2, max_fields=2).risk_after, .5)
        self.assertEqual(space.decide({}, 2, max_fields=3).risk_after, 0)
        self.assertEqual(space.decide({"r": "0"}, 1, max_fields=2).status, "budget")
        self.assertEqual(space.decide({"r": None}, 1, max_fields=2).status, "budget")
        self.assertEqual(space.decide({}, 2).risk_after, 0)
        with self.assertRaises(ValueError):
            space.decide({}, 2, max_fields=-1)

    def test_cost_cap_per_record(self):
        train, val = penguins(2007), penguins(2008)
        result = discover(train, val, METRIC_SCHEMA, max_fields=2)
        for row in val:
            trace = result.model.predict(row.fields).trace
            self.assertLessEqual(len(trace), 3)
            self.assertLessEqual(len({k for p, _ in trace for k in (p.left, p.right) if k}), 2)


class DiscoveryTests(TestCase):
    def test_date_retained_and_decoy_only_as_negative_control(self):
        train, valid = tickets(2022), tickets(2023)
        d = discover(train, valid, TICKET_SCHEMA, INITIAL)
        candidates = d.rounds[0].candidates
        relation = Projection("before", "到店日", "截止日")
        store = Projection("is", "门店", threshold="北街")
        self.assertNotIn(store, [c.rule for c in candidates])
        self.assertTrue(all(c.basis.principle.key == "deadline" for c in candidates))
        self.assertNotIn("票号", [c.rule.left for c in candidates])
        self.assertEqual(d.rounds[0].accepted, (relation,))
        self.assertEqual(d.model.projections, INITIAL + (relation,))
        other = Model(train, INITIAL + (store,), 3)
        self.assertEqual(other.score(train).accuracy, d.model.score(train).accuracy)
        self.assertGreater(d.model.score(valid).accuracy, other.score(valid).accuracy)
        self.assertIsNone(distinguish(d.model, other, train, ["门店"], allowed=lambda _: False))
        p = distinguish(d.model, other, train, ["门店"])
        self.assertNotEqual(p.first, p.second)

    def test_missing_observation_is_not_negative(self):
        d = discover(tickets(2022), tickets(2023), TICKET_SCHEMA, INITIAL)
        raw = dict(tickets(2022)[0].fields)
        del raw["截止日"]
        result = d.model.predict(raw)
        self.assertIsNone(result.decision.conclusion)
        self.assertTrue(any(v is None for _, v in result.trace))
        filtered = TICKET_SCHEMA.without("截止日")
        d = discover(tickets(2022), tickets(2023), filtered, INITIAL)
        self.assertEqual(d.model.projections, INITIAL)

    def test_unseen_test_partition_during_development(self):
        with patch("lantern.studies.study.penguins", wraps=penguins) as read:
            result = penguin_study(False)
            self.assertEqual([c.args[0] for c in read.call_args_list], [2007, 2008])
            self.assertTrue(all("test" not in r for r in result.values()))

    def test_new_domain_no_money_words(self):
        def cases(prefix, year):
            rows = []
            for i in range(24):
                raw = {"提交": date(year, 6, i+1), "限期": date(year, 6, 12)}
                rows.append(Record(prefix + str(i), raw, "及时" if i < 12 else "延误"))
            return rows
        train, valid = cases("a", 2010), cases("b", 2011)
        schema = Schema("判断是否按时", "本测试约定在限期当天提交有效", {
            "提交": Field("date", "event", "作业"),
            "限期": Field("date", "inclusive_end", "作业"),
        }, {"deadline": "按题设核对提交是否超期。"})
        d = discover(train, valid, schema, budget=1)
        self.assertEqual(d.model.score(cases("c", 2012)).correct, 24)
        with self.assertRaises(ValueError):
            discover(train, train, {})

    def test_joint_gain_and_zero_gain(self):
        def sample(prefix):
            return [Record(prefix+str(i), dict(x=x, y=y), "A" if x == y else "B")
                    for i, (x, y) in enumerate(product("01", repeat=2))]
        train, valid = sample("train"), sample("dev")
        schema = Schema("判断两次读数是否相同", "测试中的二值读数", {
            k: Field("category", "observed_category", "双开关") for k in ("x", "y")},
            {"observed": "已知输入为两个开关读数。"})
        d = discover(train, valid, schema, support=1, budget=2)
        self.assertEqual(len(d.rounds[0].accepted), 2)
        self.assertEqual(d.model.score(valid).correct, 4)
        d = discover(train, valid, schema, support=1, budget=1)
        self.assertFalse(d.rounds[0].accepted)

    def test_units_and_unavailable_values(self):
        rows = [Record(str(i), {"a": i, "b": i + 1}, str(i % 2)) for i in range(12)]
        schema = Schema("测试量纲", "人工长度和质量数据", {
            "a": Field("mm", "size", "物体"), "b": Field("kg", "size", "物体")},
            {"observed": "检查原始读数。"})
        candidates = propose(rows, (), schema)
        self.assertTrue(candidates)
        for c in candidates:
            self.assertEqual(c.rule.op, "cut")
        ratio = Projection("ratio", "a", "b", .5)
        self.assertIsNone(ratio.read({"a": 1, "b": 0}))
        self.assertIsNone(ratio.read({"a": float("nan"), "b": 1}))
        self.assertEqual(ratio.read({"a": 1, "b": 2}), "是")
        with self.assertRaises(ValueError):
            Projection("unsupported", "x")


class ReviewTests(TestCase):
    @staticmethod
    def data(prefix, reverse=False):
        rows = []
        for a, b, n in product("01", "01", range(16)):
            fields = {"a": a, "b": b, "c": n}
            hit = a == b == "1" and ((n >= 4) != reverse)
            rows.append(Record(f"{prefix}-{a}-{b}-{n}", fields, "Y" if hit else "N"))
        return rows

    def test_preview_preserves_frozen_prediction(self):
        train, dev = self.data("a"), self.data("b")
        base = Model(train, (Projection("value", "a"), Projection("value", "b")), 3, max_fields=2)
        schema = Schema("判断人工条件", "本测试提供的计数值", {
            "c": Field("unit", "observed_number", "计数器")}, {"observed": "计数是人工条件的输入。"})
        shadow = Reopened(base, train, dev, schema)
        case = {"a": "1", "b": "1", "c": 0}
        self.assertEqual(shadow.preview(case).majority, "N")
        self.assertEqual(read_fields(shadow.preview(case).trace), {"a", "b", "c"})
        self.assertEqual(base.predict(case).majority, "Y")
        self.assertTrue(shadow.reviews[0].trial_only)
        self.assertEqual(shadow.preview({"a": "1", "b": "1"}).majority, "Y")
        shifted = Reopened(base, train, self.data("c", True), schema)
        self.assertFalse(shifted.reviews[0].trial_only)
        self.assertEqual(shifted.preview(case), base.predict(case))

    def test_folds_keep_identical_measurements_together(self):
        for reader, n in ((flower_records, 150), (seed_records, 210)):
            ids = []
            for train, dev, test in folds(reader()):
                a, b, c = [{tuple(sorted(r.fields.items())) for r in rows}
                           for rows in (train, dev, test)]
                self.assertFalse((a & b) | (b & c) | (a & c))
                ids.extend(r.uid for r in test)
            self.assertEqual(len(ids), n)
            self.assertEqual(len(set(ids)), n)


class ReaderTests(TestCase):
    def test_reuses_the_same_evidence(self):
        training = [Record(str(i), dict(x=x, y=y, z=1), "A" if x == y else "B")
                    for i, (x, y) in enumerate(product((1, 2), repeat=2))]
        rules = [Projection("ratio", k, "z", 1.5) for k in ("x", "y")]
        model = Model(training, rules, 2, max_fields=3)
        asked = []
        def call(req):
            field = req["field"]
            self.assertNotIn("label", req)
            asked.append(field)
            v = "2" if field == "y" else "1"
            return dict(field=field, status="known", value=v, quote=f"{field}={v}")
        result = read_record(model, "x=1 y=2 z=1", dict(x="mm", y="mm", z="mm"), call)
        self.assertEqual(result.prediction.decision.conclusion, "B")
        self.assertEqual(sorted(asked), ["x", "y", "z"])
        self.assertEqual(len(result.evidence), 3)

    def test_missing_dates_and_conflicting_source(self):
        train = [Record(str(i), dict(a=date(2026, 1, i), b=date(2026, 1, 1)), str(i))
                 for i in (1, 2)]
        model = Model(train, [Projection("before", "a", "b")], 1)
        schema = {"a": "date", "b": "date"}
        def call(req):
            key = req["field"]
            return dict(field=key, status="known", value="2026-01-01", quote=key+"=2026-01-01")
        good = read_record(model, "a=2026-01-01 b=2026-01-01", schema, call)
        self.assertEqual(good.prediction.majority, "1")
        with self.assertRaises(ValueError):
            read_record(model, "a=2026-01-03", schema, call)
        for status in ("unknown", "conflict", "outside"):
            def missing(req):
                return dict(field=req["field"], status=status, value=None,
                            quote=None if status == "unknown" else "原文")
            report = read_record(model, "原文", schema, missing)
            if status == "unknown":
                self.assertIsNone(report.prediction.decision.conclusion)
            else:
                self.assertEqual(report.status, status)
                self.assertIsNone(report.prediction)
