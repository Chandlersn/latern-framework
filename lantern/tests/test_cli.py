"""CLI smoke tests for the first runnable Agent boundary."""

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ..cli import main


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


if __name__ == "__main__":
    unittest.main()
