"""Axis feedback accounting and lifecycle boundaries."""

import json
import unittest

from .. import (Axis, AxisFeedback, AxisQualityStore, AxisSpec)


class AxisQualityTests(unittest.TestCase):
    def spec(self):
        return AxisSpec(
            Axis("money.origin", "where did the money arrangement originate"),
            version="v1", domains=("economics",), angles=("historical",),
        )

    def feedback(self, spec, identifier, outcome, *, weight=1, source="human"):
        return AxisFeedback(
            identifier, spec.key, spec.fingerprint, "task-1", "economics@r1",
            outcome, source, "projection-task-1-1", weight,
        )

    def test_feedback_decrements_only_for_axis_related_outcomes(self):
        spec = self.spec()
        store = AxisQualityStore().register(spec)
        store = store.record(self.feedback(spec, "f-1", "accepted"))
        store = store.record(self.feedback(spec, "f-2", "path_error"))
        store = store.record(self.feedback(spec, "f-3", "wrong", weight=3,
                                           source="independent-check"))
        quality = store.quality(spec.key)
        self.assertAlmostEqual(quality.score, 0.4)
        self.assertEqual((quality.feedback_count, quality.accepted,
                          quality.path_error, quality.wrong), (5, 1, 1, 3))
        self.assertEqual(quality.recommend_status(), "quarantined")

    def test_feedback_identity_is_bound_to_axis_fingerprint_and_is_idempotent(self):
        spec = self.spec()
        store = AxisQualityStore().register(spec)
        item = self.feedback(spec, "f-1", "wrong")
        self.assertEqual(store.record(item).record(item), store.record(item))
        with self.assertRaises(ValueError):
            store.record(AxisFeedback(
                "f-1", spec.key, "0" * 64, "task-1", "economics@r1",
                "wrong", "human",
            ))

    def test_lifecycle_status_controls_eligibility_without_mutating_axis(self):
        spec = self.spec()
        store = AxisQualityStore().register(spec)
        self.assertTrue(store.eligible(spec.key))
        quarantined = store.set_status(spec.key, "quarantined")
        self.assertFalse(quarantined.eligible(spec.key))
        self.assertEqual(quarantined.quality(spec.key).axis_fingerprint, spec.fingerprint)

    def test_quality_store_round_trip_is_json_compatible(self):
        spec = self.spec()
        store = AxisQualityStore().register(spec).record(
            self.feedback(spec, "f-1", "insufficient"))
        restored = AxisQualityStore.from_dict(json.loads(json.dumps(store.to_dict())))
        self.assertEqual((restored, restored.fingerprint), (store, store.fingerprint))


if __name__ == "__main__":
    unittest.main()
