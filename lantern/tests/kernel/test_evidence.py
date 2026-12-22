"""Projection evidence descriptions and derived claim contracts."""

import json
import unittest

from lantern import (AgentRuntime, AgentTask, Axis, DerivedClaim, EvidenceRecord, Lantern,
               ReadOnlyToolRegistry, Task)


class ProjectionEvidenceTests(unittest.TestCase):
    def runtime(self):
        return AgentRuntime(
            AgentTask("task-1", "inspect one subject", permissions=(), budget=3),
            ReadOnlyToolRegistry(),
        )

    def test_evidence_and_claim_keep_provenance_and_fingerprints(self):
        evidence = EvidenceRecord(
            "e-1", "task-1", "subject", "r1", "amount", "known", 3,
            "reader-1", "subject@r1", "projection-1",
        )
        claim = DerivedClaim(
            "c-1", "task-1", "subject", "r1", "projection-1", "amount", 3,
            "verified", ("e-1",), (), "subject@r1",
        )
        self.assertEqual(evidence.fingerprint, EvidenceRecord(**evidence.to_dict()).fingerprint)
        self.assertEqual(claim.fingerprint, DerivedClaim(**claim.to_dict()).fingerprint)
        self.assertEqual(claim.to_dict()["evidence_refs"], ["e-1"])
        with self.assertRaises(ValueError):
            EvidenceRecord("e-2", "task-1", "subject", "r1", "amount", "known", 3)
        with self.assertRaises(ValueError):
            EvidenceRecord("e-3", "task-1", "subject", "r1", "amount", "conflict")

    def test_projection_materializes_evidence_and_a_claim(self):
        runtime = self.runtime()
        domain = Lantern((Axis("amount", "what is the amount"),), version="v1")
        result = runtime.project(
            Task("subject", ("amount",), revision="r1"),
            domain=domain,
            facts={"amount": 3},
        )
        self.assertEqual((result.status, result.answers["amount"]), ("resolved", 3))
        self.assertEqual(len(runtime.state.evidence), 1)
        self.assertEqual(len(runtime.state.claims), 1)
        evidence = runtime.state.evidence[0]
        claim = runtime.state.claims[0]
        self.assertEqual((evidence.axis, evidence.value, evidence.source),
                         ("amount", 3, "subject"))
        self.assertEqual((evidence.status, evidence.lifecycle), ("known", "valid"))
        self.assertEqual((claim.key, claim.value, claim.status), ("amount", 3, "verified"))
        event = runtime.state.events[-1]
        self.assertEqual(event.payload["evidence_refs"], (evidence.evidence_id,))
        self.assertEqual(event.payload["claim_refs"], (claim.claim_id,))

    def test_evidence_and_claims_round_trip_with_agent_state(self):
        runtime = self.runtime()
        domain = Lantern((Axis("amount", "what is the amount"),), version="v1")
        runtime.project(Task("subject", ("amount",)), domain=domain, facts={"amount": 3})
        payload = json.loads(json.dumps(runtime.export_state()))
        restored = self.runtime()
        restored.restore_state(payload)
        self.assertEqual(restored.state.to_dict(), runtime.state.to_dict())

    def test_projection_event_cannot_reference_missing_evidence(self):
        runtime = self.runtime()
        domain = Lantern((Axis("amount", "what is the amount"),), version="v1")
        runtime.project(Task("subject", ("amount",)), domain=domain, facts={"amount": 3})
        payload = json.loads(json.dumps(runtime.export_state()))
        payload["events"][-1]["payload"]["evidence_refs"] = ["missing"]
        with self.assertRaises(ValueError):
            runtime.restore_state(payload)

    def test_legacy_projection_event_without_evidence_refs_still_restores(self):
        runtime = self.runtime()
        domain = Lantern((Axis("amount", "what is the amount"),), version="v1")
        runtime.project(Task("subject", ("amount",)), domain=domain, facts={"amount": 3})
        payload = json.loads(json.dumps(runtime.export_state()))
        payload.pop("evidence", None)
        payload.pop("claims", None)
        payload["events"][-1]["payload"].pop("evidence_refs", None)
        payload["events"][-1]["payload"].pop("claim_refs", None)
        restored = self.runtime()
        restored.restore_state(payload)
        self.assertEqual((restored.state.evidence, restored.state.claims), ((), ()))


if __name__ == "__main__":
    unittest.main()
