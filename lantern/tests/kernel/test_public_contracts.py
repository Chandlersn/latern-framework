"""Public data classes reject incomplete or inconsistent values at construction."""

from dataclasses import replace
import unittest

from lantern import Projection
from lantern.framework import InteractionReport, Recut, ReviewOffer, RiskTable
from lantern.framework.evaluation.conditions import ConditionCandidate, condition_candidate, reduce_conditions
from lantern.tests.evaluation.test_conditions import table


class PublicContractTests(unittest.TestCase):
    def candidate(self):
        return ConditionCandidate("x", 1, 2.0, "ready", "sign", (1,), 1.0)

    def test_candidate_rejects_bad_key_cost_value_and_status(self):
        base = self.candidate()
        for changes in (
            dict(key="  "), dict(cost=0), dict(cost=-1), dict(cost=True),
            dict(value=-1.0), dict(value=float("inf")), dict(value=float("nan")),
            dict(status=""), dict(objective=""), dict(retained=(-1,)),
            dict(adaptive_average=-1.0), dict(value_support=-1),
            dict(value_uncertainty=float("inf")),
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(base, **changes)
        # A generated candidate still satisfies the same contract.
        reduction = reduce_conditions(table((0, 0, 0, 0, 1, 1, 2, 2)), objective="exact")
        generated = condition_candidate("gen", reduction, 2.0)
        self.assertEqual(generated.cost, 2)

    def test_review_offer_rejects_bad_status_cost_and_question(self):
        offer = ReviewOffer("ready", "q", 1)
        for changes in (
            dict(status=""), dict(cost=-1), dict(cost=1.5),
            dict(question="  "), dict(group="  "), dict(history="not-history"),
        ):
            with self.subTest(changes=changes), self.assertRaises((ValueError, TypeError)):
                replace(offer, **changes)
        # Zero cost is legal for a cached offer; it is not a positive price.
        self.assertEqual(replace(offer, cost=0, status="cached").cost, 0)

    def test_risk_table_rejects_incomplete_or_inconsistent_cells(self):
        cuts = tuple(Recut(i + 1, Projection("cut", f"x{i}", threshold=0), 0)
                     for i in range(3))
        good = RiskTable(cuts, (8,) * 8, (0, 8, 8, 0, 8, 0, 0, 8),
                         (7,) * 8, (0,) * 8, (), 0.0)
        for changes in (
            dict(fit_counts=(8,) * 4), dict(fit_errors=(9,) * 8),
            dict(fit_counts=(0,) * 8), dict(validation_counts=(7,) * 8,
                                            validation_errors=(-1,) * 8),
            dict(cuts=(cuts[0],) * 3), dict(probabilities=(0.5,) * 4),
            dict(probabilities=(float("inf"),) * 8), dict(validation_loss=float("nan")),
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(good, **changes)
        # Zero-cut single-cell tables are legal.
        single = replace(good, cuts=(), fit_counts=(8,), fit_errors=(1,),
                         validation_counts=(7,), validation_errors=(1,))
        self.assertEqual(len(single.fit_counts), 1)

    def test_public_evidence_objects_bind_source_and_task(self):
        from lantern.framework import AgentState, AgentTask, DerivedClaim, EvidenceRecord
        task = AgentTask("task-1", "subject", workspace=".", revision="1")
        evidence = EvidenceRecord("e-1", task.task_id, "subject", "1", "x",
                                  "known", 1, "src", "scope", "projection-1", "valid")
        claim = DerivedClaim("c-1", task.task_id, "subject", "1", "projection-1",
                             "x", 1, "verified", ("e-1",), (), "scope", None)
        state = AgentState(task, evidence=(evidence,), claims=(claim,))
        self.assertEqual(state.evidence[0].task_id, task.task_id)
        # A claim referencing evidence that is not in the same task state is
        # rejected at the state boundary, not silently accepted.
        dangling = replace(claim, evidence_refs=("missing-evidence",))
        with self.assertRaises(ValueError):
            AgentState(task, evidence=(evidence,), claims=(dangling,))


if __name__ == "__main__":
    unittest.main()
