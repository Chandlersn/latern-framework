"""Cross-call identity and trust boundaries of the public projection bundle."""

from copy import deepcopy
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from lantern import (AgentRuntime, AgentTask, Axis, JsonStateStore, Lantern, Principle,
                ReadOnlyToolRegistry, Rule, Task)
from lantern.plugin_host import handle


def request(value=1, **extra):
    return dict(subject="case", goals=["x"], axes=[dict(key="x", question="x?")],
                facts={"x": value}, **extra)


def project(value=1, **extra):
    result = handle({"operation": "project", "request": request(value, **extra)})
    if not result["ok"]:
        raise AssertionError(result["error"])
    return result["response"]["bundle"]


def index(*bundles):
    return handle({"operation": "evidence", "request": {"bundles": bundles}})


class ProjectionProvenanceTests(unittest.TestCase):
    def test_fresh_invocations_coexist_and_repeat_delivery_deduplicates(self):
        first = project()
        second = project()
        third = project(2, revision="2")
        report = index(first, second, first, third)["response"]
        self.assertEqual(report["index"]["claim_count"], 3)
        self.assertEqual(report["index"]["source_count"], 2)
        self.assertEqual(report, index(third, second, first)["response"])
        self.assertTrue(all(c["status"] == "candidate" for c in report["claims"]))

    def test_named_retry_is_stable_but_changed_input_conflicts(self):
        opts = dict(invocation_id="job", actor_id="reader", material_version="doc1")
        a = project(**opts)
        self.assertEqual(a, project(**opts))
        self.assertFalse(index(a, project(2, **opts))["ok"])
        # A different domain question may leave the observed value unchanged.
        altered = request() | opts | {"axes": [dict(key="x", question="another?")]}
        changed = handle(dict(operation="project", request=altered))["response"]["bundle"]
        self.assertFalse(index(a, changed)["ok"])
        other = [project(**(opts | {k: "other"})) for k in
                 ("actor_id", "workspace", "material_version", "version", "task_id")]
        self.assertEqual(index(a, *other)["response"]["index"]["claim_count"], 6)

    def test_edited_or_detached_claim_is_rejected(self):
        b = project()
        for field, value in (("value", 42), ("value", True), ("revision", "2"),
                             ("status", "stale"), ("evidence_refs", []),
                             ("rule_refs", ["invented"]), ("source_scope", "other")):
            edited = deepcopy(b)
            edited["agent"]["claims"][0][field] = value
            with self.subTest(field=field, value=value):
                self.assertFalse(index(edited)["ok"])
        edited = deepcopy(b)
        edited["agent"]["events"].clear()
        self.assertFalse(index(edited)["ok"])
        edited = deepcopy(b)
        edited["agent"]["evidence"][0]["value"] = 2
        self.assertFalse(index(edited)["ok"])

    def test_legacy_bundle_is_query_only(self):
        legacy = project()
        agent = legacy["agent"]
        event = agent["events"][-1]["payload"]
        event.pop("provenance", None)
        result = index(legacy)["response"]["claims"][0]
        self.assertEqual(result["status"], "candidate")
        self.assertIsNotNone(result["reason"])

    def test_actual_supported_routes_do_not_link_unrelated_observations(self):
        principle = Principle("p", "math", "a", "b", "c", "d", "ref")
        def plus(key, x, y):
            return Rule(key, (x,), y, y+"?", principle, lambda v: v[x]+1,
                        lambda v, out: out == v[x]+1)
        domain = Lantern((Axis("x", "x?"), Axis("y", "y?")),
                         (plus("left", "x", "m"), plus("right", "m", "z")), version="d1")
        runtime = AgentRuntime(AgentTask("job", "test"), ReadOnlyToolRegistry())
        runtime.project(Task("case", ("x", "y", "z")), domain=domain, facts={"x": 1, "y": 2})
        claims = {c.key: c for c in runtime.state.claims}
        refs = {r.axis: (r.evidence_id,) for r in runtime.state.evidence}
        self.assertEqual(claims["z"].rule_refs, ("left", "right"))
        self.assertEqual(claims["y"].rule_refs, ())
        self.assertEqual(claims["x"].evidence_refs, refs["x"])
        self.assertEqual(claims["z"].evidence_refs, refs["x"])
        self.assertEqual(claims["y"].evidence_refs, refs["y"])
        self.assertTrue(index(runtime.export_bundle())["ok"])

    def test_json_lines_multiple_processes(self):
        def send(operation, data):
            msg = json.dumps(dict(operation=operation, request=data)) + "\n"
            p = subprocess.run([sys.executable, "-m", "lantern.plugin_host"],
                               input=msg.encode(), capture_output=True, timeout=15, check=True)
            return json.loads(p.stdout)
        bundles = [send("project", request(i, revision=str(i)))["response"]["bundle"]
                   for i in (1, 2)]
        self.assertEqual(send("evidence", {"bundles": bundles})["response"]["index"]["claim_count"], 2)
        bundles[0]["agent"]["claims"][0]["value"] = 42
        self.assertFalse(send("evidence", {"bundles": bundles[:1]})["ok"])

    def test_distill_digest_binds_answers_and_restored_input(self):
        with TemporaryDirectory() as root:
            def distill(data):
                return handle(dict(operation="distill", request=data), state_dir=root)
            a = distill(request(1, store_key="a"))["response"]
            b = distill(request(2))["response"]
            self.assertNotEqual(a["result_digest"], b["result_digest"])
            restore = dict(restore=True, store_key="a", replay=False)
            self.assertEqual(distill(restore)["response"]["result_digest"], a["result_digest"])
            store = JsonStateStore(root)
            saved = store.load("a")
            saved["request"]["facts"]["x"] = 2
            store.save("a", saved)
            self.assertFalse(distill(restore)["ok"])
