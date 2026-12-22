from dataclasses import replace
from itertools import product
from unittest import TestCase
from unittest.mock import patch

from lantern.discovery import Model, Projection, Record
from lantern.discrete.field_plan import FieldPlan
from lantern.studies.lever import LEVER, lever_split
from lantern.examples.reader import read_record
from lantern.discrete.refinement import refine
from lantern.discrete.reopen import read_fields
from lantern.discrete.selection import balance
from lantern.theory import Field, Moment, Schema, hypotheses


GAUGE = Schema("区分四段刻度", "本测试的四组模拟刻度",
               {"x": Field("mm", "observed_number", "标尺")},
               {"observed": "检验不同阈值能否分开四组读数。"})


def scale_rows(offset):
    return [Record(f"{x}-{v}", {"x": 100*x + v}, str(x))
            for x, v in product(range(4), range(offset, offset+4))]


class CycleTests(TestCase):
    def test_local_cut_and_incremental_search(self):
        train, dev = scale_rows(0), scale_rows(10)
        baseline = balance(train, dev, GAUGE, max_fields=1)
        with patch("lantern.discrete.selection.Model", wraps=Model) as fit:
            result = refine(train, dev, GAUGE, max_fields=1)
        first, last = result.cycles
        self.assertEqual(first.search.candidates, baseline.candidates)
        self.assertEqual(first.search.choose().validation.correct, 12)
        self.assertEqual(first.pairs, 16)
        self.assertEqual(last.additions[0].origin, "path")
        self.assertEqual(last.additions[0].rows, 8)
        self.assertEqual(last.pairs, 0)
        self.assertEqual(result.stop, "resolved")
        self.assertEqual(fit.call_count, 8)  # 2**3 unique subsets across both rounds
        self.assertEqual(result.result.choose().validation.correct, 16)
        self.assertEqual(result.result.choose().validation.fields, 16)
        self.assertEqual(result.model.score(scale_rows(20)).correct, 16)

    def test_changing_validation_cannot_steer_training(self):
        train, dev = scale_rows(0), scale_rows(10)
        a = refine(train, dev, GAUGE)
        b = refine(train, [replace(r, label="0") for r in dev], GAUGE)
        def path(result):
            return [(c.search.candidates, c.guide.projections, c.additions, c.pairs) for c in result.cycles]
        self.assertEqual(path(a), path(b))
        self.assertEqual(a.stop, b.stop)
        self.assertEqual(len(a.model.projections), 3)
        self.assertEqual(b.model.projections, ())

    def test_earlier_model_may_be_kept_on_an_exact_tie(self):
        from lantern.studies.reserve import FLOWER_SCHEMA, flower_records, folds
        train, dev, _ = next(folds(flower_records()))
        result = refine(train, dev, FLOWER_SCHEMA, max_axes=4, max_fields=2)
        earlier = result.choose(keep_ties=True)
        self.assertEqual(earlier.model.projections, result.cycles[0].search.model.projections)
        self.assertNotEqual(earlier.model.projections, result.model.projections)
        self.assertEqual(earlier.validation.correct, result.choose().validation.correct)
        self.assertEqual(earlier.dimensions, result.choose().dimensions)

    def test_stopping_reasons_and_limits(self):
        def run(**kwargs):
            return refine(scale_rows(0), scale_rows(10), GAUGE, **kwargs)
        self.assertEqual(run(rounds=1).stop, "round_limit")
        self.assertEqual(run(per_round=0).stop, "no_candidate")
        self.assertEqual(run(max_axes=0).stop, "budget")
        self.assertEqual(run(max_fields=0).model.projections, ())
        for kwargs in (dict(rounds=0), dict(per_round=-1), dict(max_depth=-1)):
            with self.assertRaises(ValueError):
                run(**kwargs)
        with self.assertRaises(ValueError):
            refine(scale_rows(0), scale_rows(0), GAUGE)


class LeverTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.train, cls.dev, cls.test = lever_split()
        cls.rule = Projection("order", Moment("左重", "左距"), Moment("右重", "右距"))

    def test_all_inputs_and_mirrors_are_kept_together(self):
        self.assertEqual([len(s) for s in (self.train, self.dev, self.test)], [375, 125, 125])
        owners = {}
        for split, rows in enumerate((self.train, self.dev, self.test)):
            for row in rows:
                key = tuple(row.fields.values())
                self.assertNotIn(key, owners)
                owners[key] = split
        self.assertEqual(set(owners), set(product(range(1, 6), repeat=4)))
        self.assertTrue(all(owners[key[2:] + key[:2]] == owner for key, owner in owners.items()))

    def test_both_principles_and_matching_measurements_required(self):
        deep = lambda schema: [h for h in hypotheses(schema) if h.depth == 2]
        self.assertEqual([h.key for h in deep(LEVER)], [("order", self.rule.left, self.rule.right)])
        for remove in ("moment", "order"):
            s = replace(LEVER, links={k: v for k, v in LEVER.links.items() if k != remove})
            self.assertFalse(deep(s))
            with self.assertRaises(ValueError):
                Model(self.train, (self.rule,), 1, schema=s)
        for field in (Field("length_step", "left_arm", "另一根杠杆"),
                      Field("cm", "left_arm", "同一根理想天平")):
            self.assertFalse(deep(replace(LEVER, fields={**LEVER.fields, "左距": field})))
        self.assertFalse(deep(LEVER.without("右距")))
        swapped = Projection("order", Moment("左重", "右距"), Moment("右重", "左距"))
        with self.assertRaises(ValueError):
            Model(self.train, (swapped,), 1, schema=LEVER)

    def test_intermediate_thresholds_need_not_predict_alone(self):
        binary = lambda rows: [replace(r, label="是" if r.label == "B" else "否") for r in rows]
        result = refine(binary(self.train), binary(self.dev), LEVER, max_axes=1, budget=1,
                        max_fields=4, per_round=0)
        self.assertEqual(result.cycles[0].search.model.projections, ())
        self.assertEqual(result.model.projections, (self.rule,))
        self.assertEqual(result.model.score(binary(self.test)).accuracy, 1)
        self.assertEqual(result.cycles[1].additions[0].origin, "relation")

    def test_one_question_still_costs_four_inputs(self):
        model = Model(self.train, (self.rule,), 1, schema=LEVER, max_fields=4)
        score = model.score(self.test)
        self.assertEqual((score.correct, score.questions, score.fields), (125, 125, 500))
        restricted = Model(self.train, (self.rule,), 1, schema=LEVER, max_fields=3)
        self.assertEqual(restricted.score(self.test).questions, 0)
        row = {"左重": 3, "左距": 2, "右重": 2, "右距": 3}
        self.assertEqual(model.predict(row).majority, "B")
        self.assertEqual(model.predict({**row, "左重": 4}).majority, "L")
        self.assertEqual(model.predict({**row, "右重": 4}).majority, "R")
        for value in (None, 0, -1, .5, float("nan")):
            pred = model.predict({**row, "右距": value})
            self.assertIsNone(pred.decision.conclusion)
            self.assertEqual(read_fields(pred.trace), set(LEVER))

    def test_text_reader_requests_only_raw_values(self):
        model = Model(self.train, (self.rule,), 1, schema=LEVER, max_fields=4)
        source = "左重=2 左距=3 右重=1 右距=4"
        def call(request):
            field = request["field"]
            self.assertIn(field, LEVER)
            quote = next(q for q in source.split() if q.startswith(field))
            return dict(field=field, value=quote[-1], quote=quote, status="known")
        reading = read_record(model, source, LEVER, call)
        self.assertEqual(len(reading.evidence), 4)
        self.assertEqual(reading.prediction.majority, "L")

    def test_field_plan_can_omit_one_read_but_never_change_the_answer(self):
        model = Model(self.train, (self.rule,), 1, schema=LEVER, max_fields=4)
        plan = FieldPlan(model, {name: range(1, 6) for name in LEVER})
        reads = 0
        for row in self.train + self.dev + self.test:
            result = plan.read(row.fields.get)
            self.assertEqual(result.conclusion, model.predict(row.fields).majority)
            self.assertEqual(len(result.trace), len(dict(result.trace)))
            reads += len(result.trace)
        self.assertEqual(reads, 2220)
        self.assertEqual(reads, plan.space.decide({}, 4).expected_cost * plan.size)
        self.assertGreater(plan.space.decide({}, 3).risk_after, 0)
        # An unread value is inaccessible. The first three force a left tilt.
        answer = plan.read({"左重": 5, "左距": 4, "右重": 2}.__getitem__)
        self.assertEqual(answer.conclusion, "L")
        self.assertEqual(len(answer.trace), 3)
        self.assertIsNone(plan.read(lambda k: 3, budget=3).conclusion)
        self.assertEqual(plan.read(lambda k: 3).conclusion, "B")
        self.assertEqual(plan.read(lambda k: None).status, "unknown")
        self.assertEqual(plan.read(lambda k: 7).status, "outside")
        for bad in ({}, {k: [1, 1] for k in LEVER}, {k: [0, 1] for k in LEVER}):
            with self.assertRaises(ValueError):
                FieldPlan(model, bad)
