"""One process, independent local rechecks and deterministic conflict retention."""

import json
import unittest

from lantern import (AgentRuntime, AgentTask, Axis, ExperimentMatrix, Lantern, Principle, Rule,
                ReadOnlyToolRegistry, StrategyResult, Task, coordinate_projections)
from lantern.framework import Observation
from lantern.tests.evaluation.test_experiment_matrix import split


class CoordinationTests(unittest.TestCase):
    def setUp(self):
        self.agent = AgentTask("work", "inspect", budget=10)
        self.task = Task("case", ("x",))
        self.domain = Lantern((Axis("x", "what?"),), version="v1")

    def reader(self, x, source="original"):
        return lambda task, axis: Observation("known", x, source)

    def submit(self, actor, reader, **opts):
        runtime = AgentRuntime(self.agent, ReadOnlyToolRegistry())
        runtime.project(self.task, domain=self.domain, reader=reader, actor_id=actor, **opts)
        return json.loads(json.dumps(runtime.export_bundle()))

    def run_batch(self, bundles, readers, **opts):
        return coordinate_projections(self.agent, self.task, self.domain, bundles,
                                      readers=readers, **opts)

    def test_replay_and_repeated_source(self):
        a, b = self.reader(7), self.reader(7)
        x, y = self.submit("a", a), self.submit("b", b)
        expected = self.run_batch([x, y], {"a": a, "b": b})
        self.assertEqual(self.run_batch([y, x, y], {"b": b, "a": a}), expected)
        self.assertEqual(expected["support"], {"x": 1})
        self.assertEqual((expected["reads"], expected["spent"]), (2, 2))
        self.assertEqual(expected["answers"], {"x": 7})

    def test_conflict_and_unconfirmed_sources(self):
        a, b = self.reader(7), self.reader(9, "other")
        x, y = self.submit("a", a), self.submit("b", b)
        result = self.run_batch([x, y], {"a": a, "b": b})
        self.assertEqual(result["status"], "conflict")
        self.assertEqual(len(result["conflicts"]["x"]), 2)
        self.assertFalse(result["answers"])
        # An internally consistent projection still needs a trusted local reader.
        self.assertFalse(self.run_batch([x], {"a": self.reader(9)})["answers"])
        self.assertFalse(self.run_batch([y], {})["answers"])
        self.assertFalse(self.run_batch([x], {"a": self.reader(7, "copy")})["answers"])

    def test_frozen_control_no_gain_from_two_copies(self):
        # An identical second projection should buy no accuracy or support.
        inputs = {"r1": 3, "r2": 8, "r3": 5, "r4": 0}
        matrix = ExperimentMatrix(split(), strategies=("single", "pair"),
                                  samples=tuple(inputs), budget=16)
        for strategy, actors in (("single", "a"), ("pair", "ab")):
            predictions, cost = {}, 0
            for key, value in inputs.items():
                self.task = Task(key, ("x",))
                readers = {actor: self.reader(value) for actor in actors}
                bundles = [self.submit(actor, read) for actor, read in readers.items()]
                cost += sum(b["agent"]["events"][-1]["payload"]["spent"] for b in bundles)
                result = self.run_batch(bundles, readers)
                self.assertEqual(result["support"], {"x": 1})
                cost += result["spent"]
                predictions[key] = result["answers"]["x"]
            matrix.record(StrategyResult(strategy, 1, effective_axes=1, read_cost=cost),
                          predictions=predictions)
        report = matrix.finalize_labels(inputs)
        self.assertEqual(report["best"], "single")
        self.assertEqual({r["strategy"]: (r["test_accuracy"], r["total_cost"])
                          for r in report["comparison"]}, {"single": (1, 8), "pair": (1, 16)})

    def test_duplicate_invocation_and_obsolete_material_are_refused_before_reads(self):
        a = self.submit("a", self.reader(1), invocation_id="retry")
        b = self.submit("a", self.reader(2), invocation_id="retry")
        c = self.submit("a", self.reader(1), material_version="old")
        result = self.run_batch([a, b, c], {"a": self.reader(1)})
        self.assertEqual((result["reads"], result["answers"]), (0, {}))
        self.assertEqual({r["reason"] for r in result["rejected"]},
                         {"scope_mismatch", "conflicting_invocation"})

    def test_reader_failure_spends_budget_and_does_not_erase_other_answers(self):
        read = self.reader(2)
        def fail(task, axis):
            raise RuntimeError("private reader error")
        bundles = [self.submit(k, read) for k in "abc"]
        self.agent = AgentTask("work", "inspect", budget=2)
        result = self.run_batch(bundles, {"a": fail, "b": read, "c": read})
        self.assertEqual(result["answers"], {"x": 2})
        self.assertEqual(result["spent"], 2)
        self.assertEqual({r["reason"] for r in result["rejected"]},
                         {"verification_failed", "budget_exhausted"})
        self.assertNotIn("private reader error", str(result))

    def test_withdrawing_one_axis_invalidates_only_its_descendants(self):
        p = Principle("p", "math", "a", "b", "c", "d", "ref")
        rule = Rule("r", ("x",), "z", "z?", p, lambda v: v["x"]+1,
                    lambda v, out: out == v["x"]+1)
        self.task = Task("case", ("x", "y", "z"))
        self.domain = Lantern((Axis("x", "x?"), Axis("y", "y?")), (rule,), version="v1")
        def read(task, axis):
            return Observation("known", 1, "source-" + axis.key)
        bundle = self.submit("a", read)
        first = self.run_batch([bundle], {"a": read})
        self.assertEqual(first["answers"], {"x": 1, "y": 1, "z": 2})
        withdrawn = next(r["evidence_id"] for r in bundle["agent"]["evidence"] if r["axis"] == "x")
        second = self.run_batch([bundle], {"a": read}, withdrawn=[withdrawn])
        self.assertEqual(second["answers"], {"y": 1})
        self.assertEqual(len(second["rejected"]), 2)

    def test_withdrawal_relocks_confirmation_and_its_dependants_before_replay(self):
        from lantern.tests.support import engine, read, rule
        self.domain = engine(rule("z", "a"), rule("z", "b", key="alternate"),
                             rule("w", "z"))
        self.task = Task("case", ("z", "w", "c"), confirm=("z",), origins={"a": "original"})
        bundle = self.submit("a", read)
        first = self.run_batch([bundle], {"a": read})
        self.assertEqual(first["answers"], {"z": 1, "w": 1, "c": 1})
        record = next(r for r in bundle["agent"]["evidence"] if r["axis"] == "a")
        for ref in (record["evidence_id"], record["source_id"]):
            report = self.run_batch([bundle], {"a": read}, withdrawn=[ref])
            self.assertEqual(report["answers"], {"c": 1})
            self.assertEqual(report["reads"], 2)
