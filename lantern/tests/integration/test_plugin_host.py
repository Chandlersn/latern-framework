"""JSON-lines process adapter tests."""

import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from lantern import Axis, AxisFeedback, AxisQualityStore, AxisSpec
from lantern.framework import ProjectionRequest
from lantern.plugin_host import handle, serve


class PluginHostTests(unittest.TestCase):
    def request(self):
        return {
            "subject": "stdio-demo",
            "goals": ["amount"],
            "axes": [{"key": "amount", "question": "what is the amount"}],
            "facts": {"amount": 3},
        }

    def test_projection_request_accepts_the_language_neutral_payload(self):
        request = ProjectionRequest.from_payload(self.request())
        self.assertEqual(request.axes[0].key, "amount")
        self.assertEqual(request.facts["amount"], 3)
        self.assertNotIn("facts", request.to_dict())

    def test_handle_describe_and_project(self):
        described = handle({"id": "describe-1", "operation": "describe"})
        self.assertTrue(described["ok"])
        self.assertEqual(described["id"], "describe-1")
        self.assertEqual(described["manifest"]["plugin_id"], "lantern.projection")
        self.assertEqual(
            [item["name"] for item in described["host_operations"]],
            ["describe", "project", "architecture", "evidence", "distill",
             "axis_quality", "relations", "conditions", "review_operation", "research"],
        )

        projected = handle({"id": "project-1", "operation": "project",
                            "request": self.request()})
        self.assertTrue(projected["ok"])
        self.assertEqual(projected["id"], "project-1")
        self.assertEqual(projected["response"]["result"]["status"], "resolved")
        self.assertEqual(projected["response"]["result"]["answers"], {"amount": 3})

    def test_serve_returns_one_reply_per_input_line_and_continues_after_bad_json(self):
        stream_in = io.StringIO(
            json.dumps({"operation": "describe"}) + "\n" +
            "not-json\n" +
            json.dumps({"operation": "project", "request": self.request()}) + "\n"
        )
        stream_out = io.StringIO()
        count = serve(stream_in, stream_out)
        rows = [json.loads(line) for line in stream_out.getvalue().splitlines()]
        self.assertEqual(count, 3)
        self.assertEqual(len(rows), 3)
        self.assertTrue(rows[0]["ok"])
        self.assertEqual(rows[1]["error"]["code"], "invalid_json")
        self.assertTrue(rows[2]["ok"])

    def test_serve_routes_local_operations_and_keeps_processing(self):
        stream_in = io.StringIO(
            json.dumps({"operation": "architecture", "request": {"layers": ["kernel"]}})
            + "\n"
            + json.dumps({
                "operation": "distill",
                "request": {
                    "subject": "release",
                    "goals": ["status"],
                    "axes": [{"key": "status", "question": "what is the status"}],
                    "facts": {"status": "ready"},
                },
            })
            + "\n"
            + json.dumps({"operation": "evidence", "request": {"bundles": []}})
            + "\n"
            + json.dumps({"operation": "architecture", "request": {"layers": "kernel"}})
            + "\n"
        )
        stream_out = io.StringIO()
        self.assertEqual(serve(stream_in, stream_out), 4)
        rows = [json.loads(line) for line in stream_out.getvalue().splitlines()]
        self.assertTrue(rows[0]["ok"])
        self.assertEqual(rows[0]["response"]["manifest"]["layers"][0]["key"], "kernel")
        self.assertTrue(rows[1]["ok"])
        self.assertEqual(rows[1]["response"]["status"], "ready")
        self.assertTrue(rows[2]["ok"])
        self.assertEqual(rows[2]["response"]["index"]["evidence_count"], 0)
        self.assertFalse(rows[3]["ok"])
        self.assertEqual(rows[3]["error"]["code"], "architecture_failed")

    def test_evidence_indexes_a_projection_bundle_and_rejects_bad_bundle(self):
        projected = handle({"operation": "project", "request": self.request()})
        indexed = handle({
            "operation": "evidence",
            "request": {"bundles": [projected["response"]["bundle"]]},
        })
        self.assertTrue(indexed["ok"])
        self.assertEqual(indexed["response"]["index"]["evidence_count"], 1)
        self.assertEqual(indexed["response"]["index"]["claim_count"], 1)

        invalid = handle({"operation": "evidence", "request": {"bundles": [{}]}})
        self.assertFalse(invalid["ok"])
        self.assertEqual(invalid["error"]["code"], "evidence_failed")

    def test_distill_can_restore_a_versioned_state_across_host_calls(self):
        request = {
            "subject": "release",
            "goals": ["status"],
            "axes": [{"key": "status", "question": "what is the status"}],
            "facts": {"status": "ready"},
            "store_key": "release-status",
            "withhold": ["status"],
        }
        with TemporaryDirectory() as state_dir:
            saved = handle({"operation": "distill", "request": request}, state_dir=state_dir)
            self.assertTrue(saved["ok"])
            self.assertFalse(saved["response"]["restored"])
            restored = handle({
                "operation": "distill",
                "request": {
                    "store_key": "release-status",
                    "restore": True,
                    "withhold": ["status"],
                },
            }, state_dir=state_dir)
            self.assertTrue(restored["ok"])
            self.assertTrue(restored["response"]["restored"])
            self.assertEqual(restored["response"]["to_dict"], saved["response"]["to_dict"])

        missing_dir = handle({"operation": "distill", "request": request})
        self.assertFalse(missing_dir["ok"])
        self.assertEqual(missing_dir["error"]["code"], "distill_failed")

    def test_distill_state_survives_two_cli_processes(self):
        fresh = {
            "operation": "distill",
            "request": {
                "subject": "release",
                "goals": ["status"],
                "axes": [{"key": "status", "question": "what is the status"}],
                "facts": {"status": "ready"},
                "store_key": "cli-release",
            },
        }
        restore = {
            "operation": "distill",
            "request": {"store_key": "cli-release", "restore": True},
        }
        with TemporaryDirectory() as state_dir:
            command = [sys.executable, "-m", "lantern.plugin_host", "--state-dir", state_dir]
            first = subprocess.run(
                command,
                cwd=Path(__file__).resolve().parents[3],
                input=(json.dumps(fresh) + "\n").encode("ascii"),
                capture_output=True,
                check=False,
            )
            self.assertEqual(first.returncode, 0, first.stderr.decode("utf-8", "replace"))
            first_row = json.loads(first.stdout.decode("utf-8"))
            self.assertTrue(first_row["ok"])

            second = subprocess.run(
                command,
                cwd=Path(__file__).resolve().parents[3],
                input=(json.dumps(restore) + "\n").encode("ascii"),
                capture_output=True,
                check=False,
            )
            self.assertEqual(second.returncode, 0, second.stderr.decode("utf-8", "replace"))
            second_row = json.loads(second.stdout.decode("utf-8"))
            self.assertTrue(second_row["ok"])
            self.assertTrue(second_row["response"]["restored"])
            self.assertEqual(second_row["response"]["to_dict"], first_row["response"]["to_dict"])

    def test_quality_relations_and_conditions_operations(self):
        spec = AxisSpec(Axis("money.origin", "where did the money arrangement originate"),
                        version="v1", domains=("economics",), angles=("historical",))
        feedback = AxisFeedback(
            "feedback-1", spec.key, spec.fingerprint, "task-1", "economics@r1",
            "wrong", "human", "projection-1",
        )
        quality = handle({
            "operation": "axis_quality",
            "request": {"specs": [spec.to_dict()], "feedback": [feedback.to_dict()]},
        })
        self.assertTrue(quality["ok"])
        self.assertEqual(quality["response"]["qualities"][0]["wrong"], 1)
        self.assertNotEqual(quality["response"]["qualities"][0]["score"], 1.0)

        relation = handle({
            "operation": "relations",
            "request": {"counts": [10, 10, 10, 10], "errors": [1, 2, 3, 4]},
        })
        self.assertTrue(relation["ok"])
        self.assertEqual(relation["response"]["cells"], 4)
        self.assertIsInstance(relation["response"]["contrast_fraction"], str)

        reduced = handle({
            "operation": "conditions",
            "request": {
                "fit_counts": [10, 10, 10, 10],
                "fit_errors": [0, 0, 1, 1],
                "objective": "sign",
                "min_support": 1,
            },
        })
        self.assertTrue(reduced["ok"])
        self.assertEqual(reduced["response"]["reduction"]["status"], "ready")

        planned = handle({
            "operation": "conditions",
            "request": {
                "mode": "plan",
                "budget": 1,
                "candidates": [{
                    "key": "origin",
                    "cost": 1,
                    "value": 2,
                    "status": "ready",
                    "objective": "sign",
                    "retained": [1],
                    "adaptive_average": 1.0,
                }],
            },
        })
        self.assertTrue(planned["ok"])
        self.assertEqual(planned["response"]["plan"]["selected"], ["origin"])

        bad_relation = handle({
            "operation": "relations",
            "request": {"counts": [10], "errors": [1, 2]},
        })
        self.assertFalse(bad_relation["ok"])
        self.assertEqual(bad_relation["error"]["code"], "relations_failed")
        bad_conditions = handle({
            "operation": "conditions",
            "request": {"mode": "unknown"},
        })
        self.assertFalse(bad_conditions["ok"])
        self.assertEqual(bad_conditions["error"]["code"], "conditions_failed")
        bad_quality = handle({
            "operation": "axis_quality",
            "request": {"statuses": [{"axis_key": "missing", "status": "retired"}]},
        })
        self.assertFalse(bad_quality["ok"])
        self.assertEqual(bad_quality["error"]["code"], "axis_quality_failed")

        blocked = Axis("blocked", "what is blocked")
        quality_store = (AxisQualityStore().register(AxisSpec(blocked))
                         .set_status(blocked.key, "quarantined"))
        gated = handle({
            "operation": "project",
            "request": {
                "subject": "quality-json-demo",
                "goals": ["status"],
                "axes": [
                    {"key": "status", "question": "what is the status"},
                    {"key": "blocked", "question": "what is blocked"},
                ],
                "facts": {"status": "ready", "blocked": "hidden"},
                "quality_store": quality_store.to_dict(),
                "include_unrated": True,
            },
        })
        self.assertTrue(gated["ok"])
        self.assertEqual(gated["response"]["result"]["answers"], {"status": "ready"})
        self.assertEqual(gated["response"]["excluded_axes"], ["blocked"])
        self.assertNotIn("hidden", str(gated))
        self.assertFalse(handle(dict(operation="project",
                                     request=dict(self.request(), include_unrated=False)))["ok"])

    def test_subprocess_output_is_utf8_for_non_ascii_values(self):
        payload = {
            "operation": "project",
            "request": {
                "subject": "demo",
                "goals": ["status"],
                "axes": [{"key": "status", "question": "current status"}],
                "facts": {"status": "完成"},
            },
        }
        environment = os.environ.copy()
        environment["PYTHONUTF8"] = "0"
        environment["PYTHONIOENCODING"] = "cp936"
        process = subprocess.run(
            [sys.executable, "-m", "lantern.plugin_host"],
            cwd=Path(__file__).resolve().parents[3],
            input=(json.dumps(payload, ensure_ascii=True) + "\n").encode("ascii"),
            capture_output=True,
            check=False,
            env=environment,
        )
        self.assertEqual(process.returncode, 0, process.stderr.decode("utf-8", "replace"))
        output = process.stdout.decode("utf-8")
        self.assertIn('"status":"完成"', output)
        self.assertEqual(process.stderr, b"")

    def test_raw_utf8_nested_model_and_bad_lines_under_cp936(self):
        def line(payload):
            return (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        request = dict(subject="中文主题", goals=["x"], axes=[dict(key="x", question="进度")],
                       documents={"材料": "已完成"})
        wire = (line(dict(operation=[], id="坏请求")) + b"\xff\n" +
                line(dict(operation="project", provider="host", id="中文主题", request=request)) +
                line(dict(type="model_response", id="model-1", ok=True,
                          response=dict(axis="x", status="known", source="材料",
                                        quote="已完成", value="完成"))) +
                line(dict(operation="describe", id="完成")))
        proc = subprocess.run([sys.executable, "-m", "lantern.plugin_host"],
                              input=wire, capture_output=True, timeout=15,
                              env=dict(os.environ, PYTHONUTF8="0", PYTHONIOENCODING="cp936"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        bad, encoding, model, result, final = map(json.loads, proc.stdout.splitlines())
        self.assertEqual(bad["error"]["code"], "invalid_operation")
        self.assertEqual(encoding["error"]["code"], "invalid_encoding")
        self.assertEqual(model["type"], "model_request")
        self.assertEqual(result["response"]["result"]["answers"], {"x": "完成"})
        self.assertEqual((result["id"], final["id"]), ("中文主题", "完成"))
        self.assertFalse(handle({"operation": "evidence", "request": {}})["ok"])

    def test_unknown_provider_fails_without_running_projection(self):
        reply = handle({"id": "bad-provider", "operation": "project", "provider": "other",
                        "request": self.request()})
        self.assertFalse(reply["ok"])
        self.assertEqual(reply["id"], "bad-provider")
        self.assertEqual(reply["error"]["code"], "projection_failed")

    def test_host_provider_round_trips_model_request_inside_the_same_stream(self):
        request = {
            "subject": "host-demo",
            "goals": ["amount"],
            "axes": [{"key": "amount", "question": "what is the amount"}],
            "documents": {"note": "The amount is 7."},
        }
        outer = {"id": "host-1", "operation": "project", "provider": "host",
                 "request": request}
        stream_in = io.StringIO(
            json.dumps(outer) + "\n"
            + json.dumps({"type": "model_response", "id": "model-1", "ok": True,
                          "response": {"axis": "amount", "status": "known",
                                        "source": "note", "quote": "The amount is 7.",
                                        "value": "7"}}) + "\n"
        )
        stream_out = io.StringIO()
        self.assertEqual(serve(stream_in, stream_out), 1)
        rows = [json.loads(line) for line in stream_out.getvalue().splitlines()]
        self.assertEqual(rows[0]["type"], "model_request")
        self.assertEqual(rows[0]["request"]["operation"], "observe")
        self.assertTrue(rows[-1]["ok"])
        self.assertEqual(rows[-1]["response"]["result"]["answers"], {"amount": "7"})


    def test_research_requires_host_bridge_and_known_study(self):
        reply = handle({"id": "r1", "operation": "research", "request": {"study": "feedback"}})
        self.assertFalse(reply["ok"])
        self.assertIn("host model", reply["error"]["message"])
        class Host:
            last_total_tokens = None
            def __call__(self, request):
                raise AssertionError("must not be called for an unknown study")
        reply = handle({"id": "r2", "operation": "research",
                        "request": {"study": "not-a-study"}}, host_model=Host())
        self.assertFalse(reply["ok"])
        self.assertIn("study must be one of", reply["error"]["message"])


if __name__ == "__main__":
    unittest.main()
