"""Offline provider contracts. Use only synthetic credentials and responses."""

import json
import os
from unittest import TestCase
from unittest.mock import Mock, patch

from lantern.agnes import check
from lantern.framework import AgnesClient, AgnesError


def response(data, status=200):
    reply = Mock(status=status)
    reply.read.return_value = json.dumps(data).encode()
    return reply


def message(content, finish="stop"):
    return response({"choices": [{"finish_reason": finish, "message": {"content": content}}]})


class AgnesTests(TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"AGNES_API_KEY": "mock-credential", "AGNES_MODEL": "test-model"})
        env.start()
        self.addCleanup(env.stop)
        remote = patch("lantern.framework.providers.agnes.HTTPSConnection")
        self.https = remote.start()
        self.addCleanup(remote.stop)
        self.conn = self.https.return_value

    def test_environment_and_models(self):
        client = AgnesClient()
        self.https.assert_not_called()
        self.conn.getresponse.return_value = response({"data": [{"id": "my-model"}, {}, None]})
        self.assertEqual(client.models(), ("my-model",))
        self.https.assert_called_once_with("api.agnes-ai.cn", timeout=60)
        call = self.conn.request.call_args
        self.assertEqual(call.args, ("GET", "/v1/models"))
        self.assertEqual(call.kwargs["headers"]["Authorization"], "Bearer mock-credential")
        self.assertNotIn("mock-credential", repr(client))

    def test_both_adapters_and_secret_isolation(self):
        observation = {"axis": "marker", "status": "known", "source": "probe",
                       "quote": "标记=K7", "value": "K7"}
        proposal = {"proposals": [{"rule": "copy", "question": "q", "prediction": "p", "refutation": "r"}]}
        self.conn.getresponse.side_effect = [
            message(json.dumps(observation)), message("```json\n"+json.dumps(proposal)+"\n```")]
        check(AgnesClient())
        self.assertEqual(self.conn.close.call_count, 2)
        actions = []
        for http in self.conn.request.call_args_list:
            self.assertEqual(http.args, ("POST", "/v1/chat/completions"))
            body = http.kwargs["body"]
            self.assertNotIn(b"mock-credential", body)
            payload = json.loads(body)
            self.assertEqual(payload["model"], "test-model")
            request = json.loads(payload["messages"][1]["content"])
            actions.append(request["operation"])
            if actions[-1] == "propose":
                self.assertNotIn("documents", request)
        self.assertEqual(actions, ["observe", "propose"])

    def test_direct_answer_and_optional_usage_are_independent_of_the_previous_call(self):
        reply = response({"choices": [{"message": {"content": '{"books":132,"pages":null}'}}],
                          "usage": {"total_tokens": 42}})
        self.conn.getresponse.side_effect = [reply, message('{"proposals":[]}')]
        client = AgnesClient()
        self.assertEqual(client({"operation": "answer", "instruction": "task"}),
                         {"books": 132, "pages": None})
        self.assertEqual(client.last_total_tokens, 42)
        self.assertEqual(client({"operation": "propose"}), {"proposals": []})
        self.assertIsNone(client.last_total_tokens)

    def test_bad_responses_fail_closed(self):
        for reply in (message("private-material"), message("[]"), message("{}", "length"),
                      response({"choices": []}), response({"error": "private-material"}, 401),
                      response({"error": "private-material"}, 429)):
            self.conn.getresponse.return_value = reply
            with self.assertRaises(AgnesError) as caught:
                AgnesClient()({"operation": "observe"})
            self.assertNotIn("private-material", str(caught.exception))
            self.assertNotIn("mock-credential", str(caught.exception))

    def test_redirects_are_not_followed(self):
        self.conn.getresponse.return_value = response({}, 307)
        with self.assertRaisesRegex(AgnesError, "307"):
            AgnesClient().models()
        self.conn.request.assert_called_once()
        self.conn.close.assert_called_once()

    def test_invalid_input_does_not_send_requests(self):
        with self.assertRaises(AgnesError):
            AgnesClient(api_key="bad\r\nheader")
        with self.assertRaises(AgnesError):
            AgnesClient()({"operation": "other"})
        with self.assertRaises(ValueError):
            AgnesClient(timeout=0)
        self.https.assert_not_called()

    def test_timeouts_hide_internal_details(self):
        self.conn.request.side_effect = TimeoutError("private-material")
        with self.assertRaises(AgnesError) as caught:
            AgnesClient().models()
        self.assertNotIn("private-material", str(caught.exception))
        self.conn.close.assert_called_once()
