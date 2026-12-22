"""A role-count control must match the information available to each strategy."""

import unittest

from lantern.studies.coordination_study import run_study


class CoordinationStudyTests(unittest.TestCase):
    def test_separate_source_and_axis_effects_and_match_full_access(self):
        paused, continuous = run_study(), run_study(pause=False)
        self.assertEqual(paused["protocol"], continuous["protocol"])
        self.assertEqual(paused["report"], continuous["report"])
        report = paused["report"]
        self.assertEqual((report["status"], report["best"]), ("tie", None))
        self.assertEqual(report["leaders"], ["single_full", "split_distinct", "split_shared"])
        scores = {row["strategy"]: row for row in report["comparison"]}
        self.assertEqual(set(scores), {"single_partial", "repeat", "corroborate",
                                       "single_full", "split_distinct", "split_shared"})
        for key, score in scores.items():
            counts = paused["metrics"][key]
            settled = key in report["leaders"]
            self.assertEqual(score["test"]["total"], 9)
            self.assertEqual(counts["missing"], 0 if settled else 9)
            self.assertEqual(score["test_accuracy"], 1 if settled else 0)
            self.assertEqual(counts["checks"], 9 if settled else 0)
            self.assertEqual(counts["conflicts"], 0)
            self.assertEqual(counts["independent_confirmations"], 0)
            self.assertEqual(counts["projection"], counts["recheck"])
            self.assertEqual(counts["projection"], 9 if key == "single_partial" else 18)
            self.assertEqual(counts["source_total"],
                             18 if key in ("single_full", "split_distinct", "corroborate") else 9)
            self.assertEqual(counts["paused"], 0 if key == "single_partial" else 9)
            self.assertEqual(continuous["metrics"][key]["paused"], 0)
            self.assertEqual(score["total_cost"], counts["projection"] +
                             counts["recheck"] + counts["checks"])
            self.assertEqual(score["development"]["model_requests"], 0)
