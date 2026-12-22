"""CLI smoke tests for the first runnable Agent boundary."""

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lantern.cli import main
from lantern.framework import Observation


class LanternCliTests(unittest.TestCase):
    def invoke(self, *arguments):
        output = io.StringIO()
        errors = io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            code = main(list(arguments))
        payload = json.loads(output.getvalue()) if output.getvalue().strip() else None
        return code, payload, errors.getvalue()

    def test_init_and_modules_create_a_discovered_read_only_module(self):
        with TemporaryDirectory() as workspace, TemporaryDirectory() as state:
            code, payload, errors = self.invoke(
                "init", "--workspace", workspace, "--state-dir", state)
            self.assertEqual((code, errors), (0, ""))
            self.assertEqual(payload["modules"][0]["state"], "discovered")
            code, modules, errors = self.invoke(
                "modules", "--workspace", workspace, "--state-dir", state)
            self.assertEqual((code, errors), (0, ""))
            self.assertEqual(modules[0]["spec"]["module_id"], "workspace-read")

    def test_run_requires_approval_then_executes_one_read_only_action(self):
        with TemporaryDirectory() as workspace, TemporaryDirectory() as state:
            code, _, errors = self.invoke(
                "init", "--workspace", workspace, "--state-dir", state)
            self.assertEqual((code, errors), (0, ""))
            code, payload, errors = self.invoke(
                "run", "--workspace", workspace, "--state-dir", state)
            self.assertEqual(code, 1)
            self.assertIsNone(payload)
            self.assertIn("module approval is required", errors)
            Path(workspace, "entry.txt").write_text("ok", encoding="utf-8")
            code, payload, errors = self.invoke(
                "run", "--workspace", workspace, "--state-dir", state,
                "--actor", "alice", "--credential", "cli-token")
            self.assertEqual((code, errors), (0, ""))
            self.assertEqual(payload["result"]["status"], "completed")
            self.assertIn("entry.txt", payload["result"]["output"]["entries"])
            code, status, errors = self.invoke(
                "status", "--workspace", workspace, "--state-dir", state)
            self.assertEqual((code, errors), (0, ""))
            self.assertEqual(status["modules"][0]["state"], "unplugged")

    def test_no_approval_flag_runs_without_an_interactive_step(self):
        with TemporaryDirectory() as workspace, TemporaryDirectory() as state:
            code, payload, errors = self.invoke(
                "run", "--workspace", workspace, "--state-dir", state, "--no-approval")
            self.assertEqual((code, errors), (0, ""))
            self.assertEqual(payload["result"]["status"], "completed")

    def test_project_runs_a_local_projection_without_a_model(self):
        code, payload, errors = self.invoke(
            "project", "--subject", "demo", "--version", "demo-v1",
            "--axis", "amount=what is the amount", "--goal", "amount",
            "--fact", "amount=3")
        self.assertEqual((code, errors), (0, ""))
        self.assertEqual(payload["domain_version"], "demo-v1")
        self.assertEqual(payload["projection"]["status"], "resolved")
        self.assertEqual(payload["projection"]["answers"], {"amount": "3"})

    def test_model_project_routes_documents_through_the_provider_adapter(self):
        class FakeClient:
            model = "fake-model"

            def __init__(self, **kwargs):
                self.kwargs = kwargs

            def adapters(self, task, documents):
                def reader(current_task, axis):
                    return Observation("known", "value", "source", documents["source"])

                return {"reader": reader, "proposer": lambda *_: ()}

        with TemporaryDirectory() as workspace:
            document = Path(workspace, "source.txt")
            document.write_text("the source value", encoding="utf-8")
            with patch("lantern.cli.AgnesClient", FakeClient):
                code, payload, errors = self.invoke(
                    "model-project", "--workspace", workspace,
                    "--document", "source=source.txt",
                    "--axis", "answer=what is the answer",
                    "--goal", "answer")
            self.assertEqual((code, errors), (0, ""))
            self.assertEqual(payload["model"], "fake-model")
            self.assertEqual(payload["projection"]["answers"], {"answer": "value"})

    def test_architecture_prints_the_canonical_module_layers(self):
        code, payload, errors = self.invoke("architecture")
        self.assertEqual((code, errors), (0, ""))
        self.assertEqual(payload["version"], "1")
        self.assertIn("plugin", {layer["key"] for layer in payload["layers"]})


if __name__ == "__main__":
    unittest.main()
