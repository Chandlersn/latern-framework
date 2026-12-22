"""Reproduce the three shipped holdouts and keep scoring separate from selection."""

from dataclasses import replace
import unittest

from lantern.studies.projection_study import (DATASETS, STRATEGIES, WIDTH, _load, evaluate, run_study)


class ProjectionStudyTests(unittest.TestCase):
    def test_full_pair_and_both_cost_ledgers_survive_the_registered_holdouts(self):
        for dataset in DATASETS:
            with self.subTest(dataset=dataset):
                report = run_study(dataset)
                self.assertTrue(report["validation_selection"])
                self.assertFalse(any(report["full_space_mismatches"].values()))
                self.assertEqual(report["comparison"]["split_basis"], "disjoint_sample_ids")
                self.assertTrue(report["comparison"]["separate_test_source"])
                self.assertEqual(report["snapshot"]["digest"], report["comparison"]["snapshot_digest"])
                total = report["partitions"][-1]
                metrics = report["metrics"]
                self.assertEqual(metrics["full"]["axis_reads"], total * WIDTH)
                self.assertEqual(metrics["single"]["axis_reads"], total * WIDTH // 2)
                for key in STRATEGIES:
                    result = metrics[key]
                    self.assertEqual(result["state_differences"], 0)
                    self.assertEqual(result["changed_predictions"], 0)
                    self.assertEqual(result["missed_conflicts"], 0)
                    self.assertEqual(result["false_conflicts"], 0)
                    self.assertEqual(result["correct"] + result["wrong"] + result["abstained"], total)
                    self.assertLessEqual(result["axis_reads"], metrics["full"]["axis_reads"])
                    self.assertEqual(result["axis_reads"], result["condition_checks"])
                self.assertEqual(report["posthoc_support"]["paid"], metrics["adaptive"]["axis_reads"])
                self.assertLessEqual(report["posthoc_support"]["retained"], metrics["adaptive"]["axis_reads"])
                self.assertEqual(set(report["validation_selection"]),
                                 {key for key, n in report["validation_costs"].items()
                                  if n == min(report["validation_costs"].values())})
                for item in report["comparison"]["comparison"]:
                    self.assertEqual(item["total_cost"], 2 * metrics[item["strategy"]]["axis_reads"])
                    self.assertEqual(item["development"]["model_requests"], 0)
                if dataset == "regions":
                    self.assertGreater(report["removed"]["overlap"], 0)
                    self.assertGreater(metrics["observed_only"]["state_differences"], 0)
                    self.assertEqual(metrics["observed_only"]["changed_predictions"], 0)

    def test_replacing_test_labels_cannot_rewrite_a_frozen_plan_or_traces(self):
        schema, split, train, calibration, validation, inputs, reveal, _ = _load("regions")
        # Use a small, explicitly fingerprinted subset for the second replay.
        from lantern.framework.contracts import fingerprint
        keys = tuple(sorted(inputs))[:40]
        inputs = {k: inputs[k] for k in keys}
        split = replace(split, test=replace(split.test, fingerprint=fingerprint(keys)),
                        sample_ids=(*split.sample_ids[:3], keys))
        args = schema, split, train, calibration, validation, inputs
        calls = []

        def labels():
            calls.append(True)
            truth = reveal()
            return {k: truth[k] for k in keys}

        original = evaluate(*args, labels)
        self.assertEqual(len(calls), 1)
        changed = evaluate(*args, lambda: dict.fromkeys(inputs, "unseen"))
        self.assertEqual(changed["metrics"]["full"]["correct"], 0)
        self.assertGreater(original["metrics"]["full"]["correct"], 0)
        for key in ("protocol", "sealed", "snapshot", "validation_selection", "cuts"):
            self.assertEqual(original[key], changed[key])
