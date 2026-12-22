"""Cross-task evidence index contracts."""

import json
from tempfile import TemporaryDirectory
import unittest

from lantern import (AgentRuntime, AgentTask, Axis, DerivedClaim, EvidenceIndex,
                EvidenceRecord, JsonStateStore, Lantern, ReadOnlyToolRegistry, Task)


class EvidenceIndexTests(unittest.TestCase):
    def evidence(self, identifier, *, task="task-1", subject="subject",
                 revision="r1", axis="amount", value=3,
                 projection="projection-1"):
        return EvidenceRecord(
            identifier, task, subject, revision, axis, "known", value,
            "reader", f"{subject}@{revision}", projection,
        )

    def claim(self, identifier, evidence_id, *, task="task-1",
              subject="subject", revision="r1", projection="projection-1"):
        return DerivedClaim(
            identifier, task, subject, revision, projection, "amount", 3,
            "verified", (evidence_id,), (), f"{subject}@{revision}",
        )

    def test_merge_is_idempotent_and_queries_by_projection_fields(self):
        first = self.evidence("e-1")
        second = self.evidence("e-2", task="task-2", subject="other",
                               projection="projection-2")
        index = EvidenceIndex().merge((first, second),
                                      (self.claim("c-1", "e-1"),))
        self.assertEqual(EvidenceIndex((second, first), index.claims), index)
        replayed = index.merge((first,), (self.claim("c-1", "e-1"),))
        self.assertEqual(replayed, index)
        self.assertEqual(index.find_evidence(subject="other"), (second,))
        self.assertEqual(index.find_evidence(projection_id="projection-1"), (first,))
        self.assertEqual(index.find_claims(task_id="task-1")[0].claim_id, "c-1")

    def test_reused_identity_with_different_content_is_rejected(self):
        index = EvidenceIndex().merge((self.evidence("e-1"),))
        changed = self.evidence("e-1", value=4)
        with self.assertRaises(ValueError):
            index.merge((changed,))

    def test_claims_cannot_enter_without_indexed_evidence(self):
        with self.assertRaises(ValueError):
            EvidenceIndex((), (self.claim("c-1", "missing"),))
        with self.assertRaises(ValueError):
            EvidenceIndex().merge((), (self.claim("c-1", "missing"),))

    def test_index_round_trip_and_state_ingestion(self):
        runtime = AgentRuntime(
            AgentTask("task-1", "inspect one subject", permissions=(), budget=3),
            ReadOnlyToolRegistry(),
        )
        domain = Lantern((Axis("amount", "what is the amount"),), version="v1")
        runtime.project(Task("subject", ("amount",), revision="r1"),
                        domain=domain, facts={"amount": 3})
        index = EvidenceIndex().merge_state(runtime.state)
        restored = EvidenceIndex.from_dict(json.loads(json.dumps(index.to_dict())))
        self.assertEqual(restored, index)
        self.assertEqual(restored.fingerprint, index.fingerprint)
        self.assertEqual(len(restored.find_evidence(task_id="task-1")), 1)
        with TemporaryDirectory() as directory:
            store = JsonStateStore(directory)
            store.save("evidence", index.to_dict())
            self.assertEqual(EvidenceIndex.from_dict(store.load("evidence")), index)

    def test_queries_reject_empty_filter_names(self):
        with self.assertRaises(ValueError):
            EvidenceIndex().find_evidence(subject=" ")
        with self.assertRaises(ValueError):
            EvidenceIndex().find_claims(key=" ")

    def test_an_external_index_cannot_certify_its_own_claims(self):
        index = EvidenceIndex((self.evidence("e"),), (self.claim("c", "e"),))
        self.assertEqual(EvidenceIndex.from_dict(index.to_dict()).claims[0].status, "candidate")


if __name__ == "__main__":
    unittest.main()
