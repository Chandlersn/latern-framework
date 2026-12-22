"""Offline controls for the optional live experiment. No credentials are loaded."""

from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase
from unittest.mock import Mock, patch

from lantern.studies.agnes_experiment import (CASES, MAX_CALLS, Session, compare, direct, evaluate,
                               recorded_observations)
from lantern.framework import AgnesError
from lantern.framework.providers.agnes import AgnesOutputError


class ExperimentTests(TestCase):
    def test_recorded_readings_replay_without_credentials_and_still_check_quotes(self):
        records = recorded_observations()
        session = Session(None, readings=records, max_calls=0)
        with redirect_stdout(StringIO()):
            self.assertEqual(compare(session, "replay"), 0)
        self.assertEqual(session.calls.total(), 0)
        self.assertEqual(evaluate(session, "complete", "read_only")["answers"],
                         {"books": 132, "pages": 3})
        self.assertEqual(evaluate(session, "missing", "read_only")["readings"]["rows"][0],
                         "unknown")
        self.assertEqual(evaluate(session, "conflict", "read_only")["stop"], "conflict")
        records["complete"]["receipt"][3] = "未出现在签收记录中的引文"
        with self.assertRaises(ValueError), redirect_stdout(StringIO()):
            evaluate(Session(None, readings=records), "complete", "read_only")

    def test_rank_run_only_sends_multiple_choices_and_their_inputs(self):
        def rank(request):
            self.assertEqual(request["operation"], "propose")
            self.assertGreater(len(request["candidates"]), 1)
            self.assertNotIn("documents", request)
            return {"proposals": []}

        client = Mock(side_effect=rank, last_total_tokens=1)
        session = Session(client, readings=recorded_observations(), max_calls=14)
        with redirect_stdout(StringIO()):
            self.assertEqual(compare(session, "rank"), 0)
        self.assertGreater(client.call_count, 0)
        self.assertLessEqual(client.call_count, 14)

    def test_shared_prompt_cache_does_not_cross_document_changes_or_repeat_an_error_in_reasoning(self):
        client = Mock(last_total_tokens=10, return_value={"books": 132, "pages": 33})
        session = Session(client)
        for case in ("complete", "complete", "missing", "conflict"):
            answer = session.checked(direct, session, CASES[case])
            self.assertEqual(answer["pages"], 33)
        self.assertEqual((client.call_count, session.calls.total(), sum(session.tokens)), (3, 3, 30))
        self.assertFalse(session.retried)

    def test_structural_retry_is_bounded_and_cannot_invent_a_result(self):
        client = Mock(last_total_tokens=None, return_value={"wrong": 1})
        session = Session(client)
        for _ in range(2):
            with self.assertRaises(ValueError), redirect_stdout(StringIO()):
                session.checked(direct, session, CASES["complete"])
        self.assertEqual((client.call_count, len(session.retried)), (2, 1))
        self.assertEqual(client.call_args_list[0], client.call_args_list[1])

    @patch("lantern.studies.agnes_experiment.sleep")
    def test_service_retry_is_counted_and_never_retries_auth_or_quota_errors(self, delay):
        for status, calls in [(500, 2), (503, 2), (401, 1), (429, 1)]:
            client = Mock(side_effect=AgnesError("server", status=status))
            session = Session(client)
            with self.assertRaises(AgnesError), redirect_stdout(StringIO()):
                direct(session, CASES["complete"])
            self.assertEqual((client.call_count, session.calls.total()), (calls, calls))
            self.assertFalse(session.cache)
        self.assertEqual(delay.call_count, 2)

    def test_exhausted_budget_prevents_further_requests(self):
        client = Mock()
        session = Session(client)
        session.calls["observe"] = MAX_CALLS
        with self.assertRaises(AgnesError):
            direct(session, CASES["complete"])
        client.assert_not_called()

    def test_repeated_non_object_reply_is_isolated_from_other_documents(self):
        client = Mock(last_total_tokens=7, side_effect=[
            AgnesOutputError("bad"), AgnesOutputError("bad"), {"books": 132, "pages": None}])
        session = Session(client)
        for _ in range(2):
            with self.assertRaises(AgnesOutputError), redirect_stdout(StringIO()):
                session.checked(direct, session, CASES["complete"])
        self.assertEqual(client.call_count, 2)
        self.assertEqual(session.checked(direct, session, CASES["missing"])["books"], 132)
        self.assertEqual((sum(session.tokens), session.service_errors), (21, []))

    def test_empty_rankings_and_changed_sources_with_fixed_readings(self):
        def respond(req):
            if req["operation"] == "propose":
                return {"proposals": []}
            key, docs = req["axis"], req["documents"]
            source = {"receipt": "desk", "scan": "review", "boxes": "seal", "rows": "form"}[key]
            if key == "rows" and "待公布" in docs[source]:
                return dict(axis=key, status="unknown", source=None, quote=None, value=None)
            value = {"receipt": "132", "scan": "120" if "120" in docs["review"] else "132",
                     "boxes": "11", "rows": "4"}[key]
            return dict(axis=key, status="known", source=source, quote=docs[source], value=value)

        session = Session(Mock(side_effect=respond, last_total_tokens=None))
        base = evaluate(session, "complete", "default")
        self.assertEqual(base["stop"], "not_proposed")
        via_reader = evaluate(session, "complete", "read_only")
        ranked = evaluate(session, "complete", "adaptive")
        self.assertEqual(via_reader["answers"], {"books": 132, "pages": 3})
        self.assertEqual(via_reader["answers"], ranked["answers"])
        self.assertEqual(ranked["retained"], ["boxes", "rows"])
        self.assertEqual(ranked["replay"], "reduced")
        self.assertEqual(session.calls["observe"], 4)
        self.assertEqual(evaluate(session, "missing", "adaptive")["answers"],
                         {"books": 132, "pages": None})
        self.assertEqual(evaluate(session, "conflict", "adaptive")["stop"], "conflict")
        self.assertFalse(session.retried)
