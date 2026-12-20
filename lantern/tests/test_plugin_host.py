"""JSON-lines process adapter tests."""

import io
import json
import unittest

from ..framework import ProjectionRequest
from ..plugin_host import handle, serve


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


if __name__ == "__main__":
    unittest.main()
