"""Recompute a target from independently checked direct inputs, with no model."""

from dataclasses import replace
import json
import subprocess
import sys
import unittest

from lantern import (AgentRuntime, AgentTask, Axis, Lantern, Limits, Principle,
                ReadOnlyToolRegistry, Rule, Task, coordinate_projections)
from lantern.framework import Observation


def read(values, source):
    def reader(task, axis):
        if axis.key not in values:
            raise AssertionError("reader cannot see the other role's input")
        return Observation("known", values[axis.key], source)
    return reader


def submit(agent, domain, actor, keys, reader, **options):
    runtime = AgentRuntime(agent, ReadOnlyToolRegistry())
    runtime.project(Task("subject", tuple(keys)), domain=domain, reader=reader,
                    actor_id=actor, **options)
    return json.loads(json.dumps(runtime.export_bundle()))


class CooperativeProjectionTests(unittest.TestCase):
    def setUp(self):
        self.agent = AgentTask("batch", "review", budget=4)
        self.task = Task("subject", ("z",))
        self.p = Principle("p", "math", "a", "b", "c", "d", "ref")
        self.axes = (Axis("x", "x?", cost=2), Axis("y", "y?"))
        self.rule = Rule("sum", ("x", "y"), "z", "z?", self.p,
                         lambda v: v["x"] + v["y"], lambda v, z: z-v["x"] == v["y"])
        self.domain = Lantern(self.axes, (self.rule,), version="v1")
        self.readers = {"a": read({"x": 3}, "left"), "b": read({"y": 4}, "right")}
        self.bundles = [submit(self.agent, self.domain, actor, (key,), self.readers[actor])
                        for actor, key in zip("ab", "xy")]

    def combine(self, bundles=None, **kw):
        return coordinate_projections(self.agent, self.task, self.domain,
                                      self.bundles if bundles is None else bundles,
                                      readers=self.readers, reproject=True, **kw)

    def test_separate_operands_need_one_supported_path_not_two_votes(self):
        report = self.combine()
        self.assertEqual(report["answers"], {"z": 7})
        self.assertEqual((report["reads"], report["spent"], report["checks"]), (2, 3, 1))
        self.assertEqual((report["support"]["z"], report["confirmed"]), (2, []))
        self.assertEqual(len(report["paths"]["z"]), 1)
        route = report["paths"]["z"][0]
        self.assertEqual(route["rule_refs"], ["sum"])
        self.assertEqual(route["actors"], ["a", "b"])
        self.assertEqual(len(route["evidence_refs"]), 2)
        self.assertEqual(report, self.combine(list(reversed(self.bundles))+self.bundles))
        self.assertEqual(json.loads(json.dumps(report)), report)
        self.task = replace(self.task, confirm=("z",))
        self.assertEqual(self.combine()["status"], "needs_confirmation")
        self.assertFalse(self.combine()["answers"])

    def test_pause_resume_does_not_repeat_reads_or_emit_early(self):
        from lantern import ReprojectionSession
        calls = []
        def spy(fn):
            def observed(task, axis):
                calls.append(axis.key)
                return fn(task, axis)
            return observed
        session = ReprojectionSession(self.agent, self.task, self.domain, self.bundles,
                                      readers={k: spy(v) for k, v in self.readers.items()})
        first = session.advance(max_reads=1)
        self.assertEqual((first["status"], first["answers"], first["spent"]), ("paused", {}, 2))
        final = session.advance()
        self.assertEqual(self.combine(), final)
        final["answers"]["z"] = 42
        self.assertEqual(session.advance()["answers"], {"z": 7})
        self.assertEqual(calls, ["x", "y"])

    def test_missing_input_preserves_first_reference_without_inventing_an_answer(self):
        partial = self.combine(self.bundles[:1])
        self.assertEqual((partial["status"], partial["answers"]), ("needs_evidence", {}))
        self.assertEqual(partial["needs"], ["y"])
        self.assertEqual(list(partial["inputs"]), ["x"])
        self.assertEqual(partial["inputs"]["x"]["evidence_refs"],
                         [self.bundles[0]["agent"]["evidence"][0]["evidence_id"]])

    def test_disputed_and_failed_reads_are_charged_and_do_not_leak_errors(self):
        def failure(task, axis):
            raise RuntimeError("private")
        self.readers["a"] = failure
        result = self.combine()
        self.assertEqual((result["spent"], result["answers"]), (3, {}))
        self.assertNotIn("private", str(result))
        self.readers["a"] = lambda task, axis: Observation("conflict", source="left")
        self.assertEqual(self.combine()["status"], "conflict")

    def test_different_invocations_of_one_reader_reuse_the_local_observation(self):
        self.bundles.append(submit(self.agent, self.domain, "a", ("x",), self.readers["a"]))
        result = self.combine()
        self.assertEqual((result["reads"], result["support"]), (2, {"z": 2}))
        self.assertEqual(len(result["inputs"]["x"]["evidence_refs"]), 2)

    def test_insufficient_budget_revocation_and_inconsistent_source(self):
        report = self.combine(limits=Limits(read_budget=2))
        self.assertEqual((report["status"], report["spent"]), ("read_limit", 2))
        self.assertFalse(report["answers"])
        self.assertEqual(self.combine(limits=Limits(checks=0))["status"], "check_limit")
        ref = self.bundles[0]["agent"]["evidence"][0]
        for blocked in [ref["evidence_id"], ref["source_id"]]:
            report = self.combine(withdrawn=[blocked])
            self.assertEqual((report["answers"], report["reads"]), ({}, 1))
        self.readers["b"] = read({"y": 4}, "changed")
        self.assertFalse(self.combine()["answers"])
        self.readers["b"] = read({"y": 5}, "right")
        self.assertFalse(self.combine()["answers"])

    def test_conflicting_inputs_block_descendants_only(self):
        self.task = Task("subject", ("y", "z"))
        self.readers["c"] = read({"x": 5}, "third")
        self.bundles.append(submit(self.agent, self.domain, "c", ("x",), self.readers["c"]))
        self.agent = replace(self.agent, budget=6)
        report = self.combine()
        self.assertEqual((report["status"], report["answers"]), ("conflict", {"y": 4}))
        self.assertEqual(len(report["conflicts"]["x"]), 2)
        self.assertEqual(report["checks"], 0)

    def test_foreign_scope_altered_definition_and_derived_claim_rejected(self):
        for other in (replace(self.agent, workspace="elsewhere"), replace(self.agent, task_id="x")):
            bad = submit(other, self.domain, "a", ("x",), self.readers["a"])
            self.assertEqual(self.combine([bad])["reads"], 0)
        wrong = Lantern((Axis("x", "different question"),), version="v1")
        self.assertEqual(self.combine([submit(self.agent, wrong, "a", ("x",), self.readers["a"])])["reads"], 0)
        result = submit(self.agent, self.domain, "a", ("z",), read({"x": 3, "y": 4}, "s"))
        self.assertEqual(self.combine([result])["reads"], 0)

    def test_separate_axis_subsets_can_contribute_to_local_domain(self):
        pieces = [submit(self.agent, Lantern((axis,), version="v1"), actor, (axis.key,),
                         self.readers[actor]) for actor, axis in zip("ab", self.axes)]
        self.assertEqual(self.combine(pieces)["answers"], {"z": 7})

    def test_two_plugin_host_processes_supply_only_their_own_axis(self):
        bundles = []
        for actor, axis, value in zip("ab", self.axes, (3, 4)):
            facts = {axis.key: value}
            self.readers[actor] = read(facts, self.task.subject)
            request = dict(task_id=self.agent.task_id, subject=self.task.subject, actor_id=actor,
                           goals=[axis.key], version=self.domain.version, facts=facts,
                           axes=[dict(key=axis.key, question=axis.question, cost=axis.cost)])
            packet = json.dumps(dict(operation="project", request=request)) + "\n"
            process = subprocess.run([sys.executable, "-m", "lantern.plugin_host"],
                                     input=packet.encode(), capture_output=True, timeout=15, check=True)
            response = json.loads(process.stdout)
            self.assertTrue(response["ok"], response)
            bundles.append(response["response"]["bundle"])
        report = self.combine(bundles)
        self.assertEqual(report["answers"], {"z": 7})
        self.assertEqual(report["support"], {"z": 1})
        self.assertEqual(report["paths"]["z"][0]["actors"], ["a", "b"])

    def test_rule_conflicts_retain_both_paths_and_do_not_vote(self):
        rules = tuple(Rule("from-"+k, (k,), "z", "z?", self.p,
                           lambda v, k=k: v[k], lambda v, out, k=k: out == v[k]) for k in "xy")
        self.domain = Lantern(self.axes, rules, version="v1")
        report = self.combine()
        self.assertEqual((report["status"], report["answers"]), ("conflict", {}))
        trace = report["rule_conflicts"]["trace"]
        self.assertEqual({s["rule"]: s["value"] for s in trace["z"]["rules"]},
                         {"from-x": 3, "from-y": 4})
        self.assertEqual(trace["x"]["observations"][0]["actor_id"], "a")
        self.assertEqual(trace["y"]["observations"][0]["actor_id"], "b")

    def test_unchecked_competing_read_cannot_be_ignored_when_budget_runs_out(self):
        self.readers["c"] = read({"x": 5}, "third")
        self.bundles.append(submit(self.agent, self.domain, "c", ("x",), self.readers["c"]))
        report = self.combine(limits=Limits(read_budget=3))
        self.assertEqual((report["status"], report["answers"], report["spent"]), ("read_limit", {}, 3))
        self.assertEqual(report["rejected"][0]["reason"], "budget_exhausted")

    def test_recheck_requires_explicit_opt_in(self):
        report = coordinate_projections(self.agent, self.task, self.domain, self.bundles,
                                        readers=self.readers)
        self.assertEqual((report["reads"], report["answers"]), (0, {}))
        with self.assertRaises(TypeError):
            coordinate_projections(self.agent, self.task, self.domain, self.bundles,
                                   readers=self.readers, reproject="false")

    def test_aliases_and_overlapping_composite_sources_cannot_self_confirm(self):
        rules = tuple(Rule("from-"+k, (k,), "z", "z?", self.p,
                           lambda v, k=k: v[k], lambda v, out, k=k: out == v[k]) for k in "xy")
        self.domain = Lantern(self.axes, rules, version="v1")
        self.readers["b"] = read({"y": 3}, "right")
        self.bundles = [submit(self.agent, self.domain, actor, (key,), self.readers[actor])
                        for actor, key in zip("ab", "xy")]
        self.task = replace(self.task, confirm=("z",))
        self.assertEqual(self.combine()["confirmed"], ["z"])
        self.task = replace(self.task, origins={"left": ("root", "other"), "right": "root"})
        direct = self.domain.run(self.task, reader=lambda t, axis:
                                 self.readers["a" if axis.key == "x" else "b"](t, axis))
        self.assertEqual(direct.status, "needs_confirmation")
        report = self.combine()
        self.assertEqual((report["status"], report["answers"]), ("needs_confirmation", {}))
