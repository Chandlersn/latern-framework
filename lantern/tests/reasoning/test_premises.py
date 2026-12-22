"""Premise diagnostics use only the evidence of the selected task version."""

from dataclasses import replace
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from lantern import Premise, PremiseRequirement
from lantern.framework import Field, Lantern, Limits, Observation, Task
from lantern.examples.premise_demo import build, inspect, reader_for
from lantern.tests.support import engine, rule, task
from lantern.tests.support import read, step


class PremiseTests(TestCase):
    def setUp(self):
        self.app, self.task = build()
        self.full = Premise("full", "每箱 12 册", ("pack",), ("count",), self.task.subject)
        self.origins = {"desk_a": "A", "desk_b": "B", "inventory_c": "C"}

    def test_dropping_the_only_book_count_removes_a_check_not_an_answer(self):
        out, report = inspect()
        self.assertEqual(out.result.answers, {"books": 132})
        self.assertEqual(out.reduction.plan.axes, ("a", "b"))
        before, after = report.before["books"], report.after["books"]
        self.assertEqual((before.status, after.status), ("unconfirmed", "unsupported"))
        self.assertIs(before.common, False)
        self.assertIs(after.common, True)
        self.assertEqual([before.paths[i].relation for i in before.cross_pair],
                         ["uses", "bypasses"])
        self.assertEqual([before.paths[i].observations for i in before.surviving], [("c",)])
        self.assertFalse(before.disjoint)
        self.assertEqual((report.lost_checks, report.lost_bypasses), (("books",), ("books",)))
        self.assertEqual((report.dormant, report.lost_confirmations), (("c",), ()))

    def test_missing_count_was_never_available_to_lose(self):
        out, report = inspect(None)
        self.assertEqual(out.result.answers, {"books": 132})
        self.assertEqual(report.unavailable, ("c",))
        self.assertFalse(report.dormant or report.unread or report.lost_checks
                         or report.lost_bypasses or report.lost_confirmations)
        for f in (report.before["books"], report.after["books"]):
            self.assertTrue(f.common)
            self.assertEqual(f.status, "unsupported")

    def test_no_answer_recovery_after_conflict_or_incomplete_audit(self):
        out, report = inspect(130)
        self.assertEqual(out.stop, "conflict")
        self.assertIsNone(report)
        with self.assertRaises(ValueError):
            out.diagnose(self.full)
        for params in (dict(reader=reader_for(130)), dict(reader=reader_for(132), limits=Limits(checks=0))):
            with self.assertRaises(ValueError):
                self.app.diagnose(self.app.run(self.task, **params), self.full)
        short = self.app.simplify(self.task, reader=reader_for(130))
        with self.assertRaises(ValueError):
            short.diagnose(self.full)

    def test_only_the_direct_count_does_not_confirm_itself(self):
        def reader(t, a):
            return reader_for(132)(t, a) if a.key == "c" else Observation("unknown")

        result = self.app.run(self.task, reader=reader)
        report = self.app.diagnose(result, self.full)
        self.assertIsNone(report.after)
        self.assertEqual(report.before["books"].status, "unconfirmed")
        self.assertFalse(report.before["books"].cross_check)
        self.assertEqual(result.status, "needs_confirmation")

    def test_distinguish_unread_from_unknown_in_one_route(self):
        app = engine(rule("x", "a", "b"))
        result = app.run(task("x"), reader=lambda *_: Observation("unknown"))
        report = app.diagnose(result, self.full)
        self.assertEqual((report.unavailable, report.unread), (("a",), ("b",)))
        self.assertIsNone(report.before["x"].common)

    def test_diagnosis_is_repeatable_without_rereading_or_running_the_domain(self):
        reader = Mock(wraps=reader_for(132))
        session = self.app.session(reader=reader)
        for _ in range(2):
            out = session.ask(self.task, strategy="minimal")
            snapshot = out.to_dict()
            with patch("lantern.framework.engine._Execution.run", side_effect=AssertionError):
                p = out.diagnose(self.full, origins=self.origins)
                self.assertEqual(p, out.reduction.diagnose(self.full, origins=self.origins))
            self.assertEqual(p.lost_checks, ("books",))
            self.assertEqual(snapshot, out.to_dict())
            self.assertEqual(reader.call_count, 3)
            with self.assertRaises(TypeError):
                p.before["books"] = None
            data = json.dumps(p.to_dict(), ensure_ascii=False)
            self.assertNotIn("132", data)
            self.assertNotIn("甲清点", data)
            self.assertIn("inventory_c", data)

    def test_unknown_scope_and_missing_registration_are_conservative(self):
        out, _ = inspect()
        for spec in (replace(self.full, scope="另一批"), replace(self.full, bypasses=())):
            report = out.diagnose(spec, origins=self.origins)
            f = report.before["books"]
            self.assertEqual(f.status, "unknown")
            self.assertIsNone(f.common)
            self.assertIsNone(f.cross_check)
            self.assertFalse(report.lost_checks or report.lost_bypasses)

    def test_missing_origin_is_not_proof_of_an_independent_check(self):
        out, _ = inspect()
        report = out.diagnose(self.full, origins={"desk_a": "A", "desk_b": "B"})
        f = report.before["books"]
        self.assertIsNone(f.cross_check)
        self.assertEqual(f.paths[f.surviving[0]].unmapped, ("inventory_c",))
        self.assertFalse(report.lost_checks)
        self.assertEqual(report.lost_bypasses, ("books",))

    def test_uncertain_after_reduction_does_not_count_as_confirmed_loss(self):
        app = engine(step("x", "a", key="xa", basis="pack"), step("x", "b", key="xb"),
                     step("x", "c", key="xc"))
        short = app.simplify(Task("s", ("x",), confirm=("x",)), reader=read)
        spec = Premise("full", "每箱装满", ("pack",), ("other",))
        # a and c have distinct roots. The retained b could be a reprint of a.
        p = short.diagnose(spec, origins={"a": "A", "c": "C"})
        self.assertTrue(p.before["x"].cross_check)
        self.assertIsNone(p.after["x"].cross_check)
        self.assertEqual(p.before["x"].status, "unknown")
        self.assertFalse(p.lost_checks or p.lost_confirmations)
        for origin, expected in (("A", ("x",)), ("B", ())):
            p = short.diagnose(spec, origins={"a": "A", "b": origin, "c": "C"})
            self.assertEqual(p.lost_checks, expected)
            self.assertEqual(p.lost_confirmations, ("x",))

    def test_unchanged_selection_and_single_result_keep_the_same_evidence(self):
        app = engine(step("x", "a", key="xa", basis="pack"), step("x", "b", key="xb"),
                     keys=("a", "b"))
        t = Task("s", ("x",), confirm=("x",))
        spec = Premise("full", "每箱装满", ("pack",), ("other",))
        roots = {"a": "A", "b": "B"}
        short = app.simplify(t, reader=read)
        self.assertEqual(short.status, "unchanged")
        p = short.diagnose(spec, origins=roots)
        self.assertEqual(p.before, p.after)
        out = app.evolve(t, reader=read, simplify=False)
        baseline = out.diagnose(spec, origins=roots)
        self.assertIsNone(baseline.after)
        self.assertEqual(baseline.before, p.before)

    def test_independence_is_based_on_disjoint_originals_including_composites(self):
        out, _ = inspect()
        unrelated = Premise("other", "另一项约定", ("other",), ("pack", "count"))
        for mapping, expected in ((self.origins, "satisfied"), ({}, "unknown"),
                                  (dict.fromkeys(self.origins, "one"), "unconfirmed"),
                                  ({"desk_a": ("A", "C"), "desk_b": "C",
                                    "inventory_c": "C"}, "unconfirmed")):
            with self.subTest(mapping=mapping):
                p = out.diagnose(unrelated, origins=mapping)
                for f in (p.before["books"], p.after["books"]):
                    self.assertEqual(f.status, expected)
                    self.assertEqual(bool(f.disjoint), expected == "satisfied")

    def test_registration_requires_nonempty_disjoint_keys_and_terminal_origins(self):
        for keys in ((), "pack", ("pack", "pack"), ("count",)):
            with self.assertRaises(ValueError):
                replace(self.full, uses=keys)
        out, _ = inspect()
        for mapping in ({"desk_a": ()}, {"A": "B", "B": "A"}, {"A": "B", "B": "C"}):
            with self.assertRaises(ValueError):
                out.diagnose(self.full, origins=mapping)

    def test_only_the_shared_premise_loses_its_alternative(self):
        keys = ("pq", "qr", "pr")
        app = engine(*(step("x", src, key="x"+src, basis=k) for src, k in zip("abc", keys)))
        short = app.simplify(Task("s", ("x",), confirm=("x",)), reader=read)
        self.assertEqual(short.plan.axes, ("a", "b"))
        for k in "pqr":
            spec = Premise(k, k, tuple(i for i in keys if k in i), tuple(i for i in keys if k not in i))
            p = short.diagnose(spec, origins={s: s for s in "abc"})
            self.assertTrue(p.before["x"].cross_check)
            self.assertEqual(p.lost_checks, ("x",) if k == "q" else ())

    def test_summary_without_the_original_path_is_not_a_fresh_witness(self):
        app = engine(rule("x", "a", "b"))
        memory = app.run(task("x"), {"a": 1, "b": 2}).memory
        result = app.run(task("x"), memory=memory)
        f = app.diagnose(result, self.full).before["x"]
        self.assertEqual(f.status, "unknown")
        self.assertTrue(f.paths[0].seeds)
        self.assertFalse(f.surviving)

    def test_foreign_audit_and_wrong_task_are_rejected(self):
        result = self.app.run(self.task, reader=reader_for(132))
        for bad in (replace(result, version="other"), replace(result, task=task("x")),
                    replace(result, audit=())):
            with self.assertRaises(ValueError):
                self.app.diagnose(bad, self.full)

    def test_recorded_r17_keeps_a_cross_check_but_loses_double_confirmation(self):
        from lantern.studies.agnes_experiment import (DOCUMENTS, SUBJECT, UNITS, _replay_reading, axis,
                                       domain, recorded_observations)

        data = recorded_observations()["complete"]
        d = domain().domain
        fields = {k: Field(UNITS[k], k, SUBJECT) for k in data}
        app = Lantern.from_types([axis(k) for k in data], fields, d.operators, d.targets,
                                 version="R17-registered")
        t = Task(SUBJECT, ("books", "pages"), confirm=("books",))

        def reader(t, a):
            return _replay_reading(t, a, data[a.key], DOCUMENTS, DOCUMENTS)

        out = app.evolve(t, reader=reader, strategy="minimal")
        # The detail form tests the page threshold via boxes * 12 as well.
        spec = Premise("box", "每箱 12 册", ("pack", "detail"), ("signed", "count", "short"), SUBJECT)
        report = out.diagnose(spec, origins={s: s for s in DOCUMENTS})
        self.assertEqual(out.result.answers, {"books": 132, "pages": 3})
        self.assertEqual(report.dormant, ("scan",))
        self.assertTrue(report.after["books"].cross_check)
        self.assertFalse(report.lost_checks or report.lost_bypasses)
        self.assertEqual(report.lost_confirmations, ("books",))
        self.assertEqual(report.before["books"].status, "satisfied")
        self.assertEqual(report.after["books"].status, "unconfirmed")
        self.assertEqual(report.before["pages"].status, "unsupported")

        session = app.session(reader=reader)
        cross = PremiseRequirement("books", spec)
        first = replace(t, preserve=(cross,), origins={s: s for s in DOCUMENTS})
        second = replace(first, preserve=(cross, replace(cross, kind="confirmation")))
        light = session.ask(first, strategy="minimal")
        robust = session.ask(second, strategy="minimal")
        self.assertEqual((light.preservation.cost, robust.preservation.cost), (3, 4))
        self.assertEqual(robust.focus.awakened, ("scan",))
        self.assertEqual(robust.spent, 0)
        self.assertEqual(robust.diagnose(spec).lost_confirmations, ())
        self.assertEqual(session.distill(max_axes=3).status, "capacity")
        saved = session.distill()
        self.assertEqual(saved.replay(second).answers, out.result.answers)
        effect = saved.without("scan")
        self.assertFalse(effect.lost or effect.unconfirmed)
        self.assertEqual(tuple(g.kind for g in effect.premise_gaps), ("confirmation",))
