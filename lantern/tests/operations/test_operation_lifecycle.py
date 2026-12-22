"""Host binding, protected answers and persistent dormant operation trials."""

from dataclasses import replace
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from lantern import (Axis, Field, JsonStateStore, Lantern, OperationActivationManager,
                OperationBinding, OperationCatalog, OperationTrigger, PartitionIdentity,
                Principle, Rule, Task, generate_candidates)


P = Principle("balance", "arithmetic", "net equals inflow less outflow", "same interval",
              "add outflow to recover inflow", "recovered inflow differs", "subtraction")
FIELDS = {"x": Field("unit", "inflow", "period"), "y": Field("unit", "outflow", "period")}
NET = Field("unit", "net", "period")
PARTS = (PartitionIdentity("A", "1", "fit"), PartitionIdentity("B", "1", "validation"))
REVISED = (PARTS[0], PartitionIdentity("B", "2", "new-validation"))
TRIGGER = OperationTrigger("projection_collision", "net", "observation:7")


def difference(c):
    return Rule(c.key, c.input_keys, "net", "net?", c.principle,
                lambda v: v["x"] - v["y"], lambda v, y: y + v["y"] == v["x"],
                operator="difference", field=NET)


def ratio(c):
    return Rule(c.key, c.input_keys, "share", "share?", c.principle,
                lambda v: v["net"] / v["x"], lambda v, y: y * v["x"] == v["net"],
                operator="ratio", field=Field("coefficient", "share", "period"))


DIFF = OperationBinding(P, "difference", tuple(FIELDS.items()), NET, difference)
RATIO = OperationBinding(replace(P, key="share", premise="net share of inflow",
                                 prediction="multiply by inflow to recover net",
                                 refutation="recovered net differs", source="division",
                                 condition="nonzero inflow"),
                         "ratio", (("net", NET), ("x", FIELDS["x"])),
                         Field("coefficient", "share", "period"), ratio)
CATALOG = OperationCatalog("1", (DIFF, RATIO))


def base():
    dependent = Rule("copy", ("net",), "guard", "guard?", P,
                     lambda v: v["net"], lambda v, y: y == v["net"])
    return Lantern([Axis(k, k) for k in ("x", "y", "net", "guard", "noise")], (dependent,), version="v0")


def manager():
    return OperationActivationManager(base(), catalog=CATALOG, protected=("guard",))


def proposal(parts=PARTS):
    item, = generate_candidates([TRIGGER], FIELDS, CATALOG, parts)
    return item.candidate


def rows(parts=PARTS, *, guard=8):
    return {p: {"private-sample-" + p.source: ({"x": 5, "y": 2, "guard": value}, 3)}
            for p, value in zip(parts, (3, guard))}


def corrected():
    return {REVISED[0]: rows()[PARTS[0]],
            REVISED[1]: {"corrected": ({"x": 6, "y": 2, "guard": 4}, 4)}}


def restore(payload, registry=None):
    return OperationActivationManager.restore_bundle(
        base(), payload, registry or {}, catalog=CATALOG, protected=("guard",))


class OperationLifecycleTests(unittest.TestCase):
    def test_catalog_is_order_independent_and_requires_exact_ordered_fields(self):
        reversed_catalog = OperationCatalog("1", (RATIO, DIFF))
        self.assertEqual(CATALOG.fingerprint, reversed_catalog.fingerprint)
        fields = dict(reversed(tuple(FIELDS.items())))
        items = generate_candidates([TRIGGER, TRIGGER], fields, reversed_catalog, PARTS)
        self.assertEqual([i.candidate for i in items], [proposal()])
        self.assertEqual(items[0].candidate.input_keys, ("x", "y"))
        self.assertFalse(generate_candidates([TRIGGER], {**fields, "y": fields["x"]}, CATALOG, PARTS))
        reverse = replace(TRIGGER, slots=(fields["y"], fields["x"]))
        self.assertFalse(generate_candidates([reverse], fields, CATALOG, PARTS))
        self.assertFalse(generate_candidates([TRIGGER], fields, OperationCatalog("0", ()), PARTS))
        with self.assertRaises(ValueError):
            generate_candidates([TRIGGER], fields, CATALOG, PARTS, bindings={"balance": ("ratio",)})
        self.assertNotIn("factory", json.dumps(CATALOG.to_dict()))

    def test_catalog_rejects_ambiguous_or_invalid_declarations(self):
        with self.assertRaises(ValueError):
            OperationCatalog("1", (DIFF, DIFF))
        with self.assertRaises(ValueError):
            OperationCatalog("1", (DIFF, replace(RATIO, principle=replace(P, source="other"))))
        with self.assertRaises(ValueError):
            replace(DIFF, output=replace(NET, scope="other"))
        with self.assertRaises(ValueError):
            replace(DIFF, output=replace(NET, unit="other"))
        with self.assertRaises(ValueError):
            OperationActivationManager(base(), protected=("typo",))

    def test_catalog_proposals_cannot_fall_back_to_unregistered_trials(self):
        from lantern.plugin_host import handle
        c = proposal()
        request = {"candidate": c.to_dict()}
        static = handle({"operation": "review_operation", "request": request})
        self.assertEqual(static["response"]["candidate_fingerprint"], c.fingerprint)
        for catalog in (None, replace(CATALOG, version="2")):
            with self.assertRaisesRegex(ValueError, "catalog"):
                OperationActivationManager(base(), catalog=catalog).trial(c, difference, rows())

    def test_untrusted_data_cannot_change_factory_or_semantics(self):
        m = manager()
        alternate = Mock(wraps=difference)
        with self.assertRaisesRegex(ValueError, "factory"):
            m.trial(proposal(), alternate, rows())
        alternate.assert_not_called()
        for kwargs in (dict(input_keys=("y", "x")), dict(inputs=tuple(reversed(proposal().inputs))),
                       dict(principle=replace(P, source="wrong")), dict(output=("other", "unit")),
                       dict(input_scope="other", output_scope="other")):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, "not registered"):
                m.trial(replace(proposal(), **kwargs), difference, rows())
        self.assertFalse(m.history)

    def test_typed_parent_cannot_be_silently_relabelled(self):
        typed = Lantern.from_types([Axis(k, k) for k in FIELDS],
                                   dict(FIELDS, x=replace(FIELDS["x"], role="other")),
                                   (), {"net": NET}, version="v0")
        with self.assertRaisesRegex(ValueError, "parent field"):
            CATALOG.resolve(proposal(), typed)

    def test_two_positive_gains_must_not_hide_a_protected_conflict(self):
        simple = OperationActivationManager(base(), catalog=CATALOG)
        self.assertEqual(simple.trial(proposal(), difference, rows()).status, "validated")
        guarded = manager()
        dormant = guarded.trial(proposal(), difference, rows())
        self.assertEqual(dormant.status, "dormant")
        report, = guarded.dormant
        self.assertEqual(report.gains, (1, 1))
        issue, = report.issues
        self.assertEqual((issue.partition, issue.goal, issue.reason),
                         ("validation", "guard", "protected_regression"))
        self.assertTrue(issue.sample_ref)
        self.assertNotIn("private-sample", json.dumps(guarded.export_bundle()))
        with self.assertRaises(ValueError):
            guarded.activate(dormant, difference, version="v1")
        self.assertEqual(guarded.generation, 0)

    def test_uncovered_protected_goal_blocks_activation(self):
        m = manager()
        m.trial(proposal(), difference, rows(guard=None))
        self.assertEqual(m.dormant[0].issues[0].reason, "protected_uncovered")

    def test_wake_requires_fresh_material_in_a_failed_partition(self):
        m = manager()
        m.trial(proposal(), difference, rows())
        prior = m.dormant[0]
        for parts, material in ((PARTS, rows(guard=3)), (REVISED, rows(REVISED))):
            with self.assertRaises(ValueError):
                m.wake(prior.digest, parts, material)
        other = (PartitionIdentity("A", "2", "new-fit"), PARTS[1])
        fresh_fit = {other[0]: {"new": ({"x": 8, "y": 1, "guard": 7}, 7)},
                     other[1]: rows()[PARTS[1]]}
        with self.assertRaisesRegex(ValueError, "failed partition"):
            m.wake(prior.digest, other, fresh_fit)
        with self.assertRaises(ValueError):
            m.trial(replace(proposal(REVISED), key="renamed"), difference, rows(REVISED))
        unrelated = rows(REVISED)
        unrelated[REVISED[1]]["private-sample-B"][0]["noise"] = 42
        with self.assertRaises(ValueError):
            m.wake(prior.digest, REVISED, unrelated)
        self.assertEqual(m.history, (prior,))

    def test_dropping_counterexample_is_not_new_material(self):
        m = manager()
        source = rows()
        source[PARTS[1]].update(corrected()[REVISED[1]])
        m.trial(proposal(), difference, source)
        with self.assertRaises(ValueError):
            m.wake(m.dormant[0].digest, REVISED, corrected())

    def test_new_failure_invalidates_old_approval_and_preserves_counterexample(self):
        m = manager()
        passed = m.trial(proposal(), difference, rows(guard=3))
        m.trial(proposal(REVISED), difference, rows(REVISED))
        with self.assertRaisesRegex(ValueError, "local trial"):
            m.activate(passed, difference, version="v1")
        self.assertEqual(len(m.history), 2)

    def test_dormant_history_survives_a_new_process_and_only_a_local_trial_can_activate(self):
        m = manager()
        m.trial(proposal(), difference, rows())
        with TemporaryDirectory() as root:
            store = JsonStateStore(root)
            store.save("sleep", m.export_bundle())
            script = """
import sys
from lantern.tests.operations.test_operation_lifecycle import (
    JsonStateStore, REVISED, corrected, difference, restore)
store = JsonStateStore(sys.argv[1])
m = restore(store.load("sleep"))
passed = m.wake(m.dormant[0].digest, REVISED, corrected())
m.activate(passed, difference, version="v1")
store.save("awake", m.export_bundle())
"""
            subprocess.run([sys.executable, "-c", script, root], check=True, timeout=20)
            result = restore(store.load("awake"), {"v1": (proposal(REVISED), difference, corrected())})
        self.assertEqual(result.history[0], m.history[0])
        self.assertEqual([t.candidate.status for t in result.history], ["dormant", "validated"])
        self.assertFalse(result.dormant)
        with self.assertRaises(ValueError):
            result.wake(m.dormant[0].digest, REVISED, corrected())
        with self.assertRaises(ValueError):
            result.activate(result.history[-1].candidate, difference, version="v2")
        answer = result.active_domain("v1").run(Task("case", ("net",)), {"x": 9, "y": 2})
        self.assertEqual(answer.answers, {"net": 7})

    def test_changed_policy_history_or_local_rows_refuse_replay(self):
        m = manager()
        passed = m.trial(proposal(), difference, rows(guard=3))
        m.activate(passed, difference, version="v1")
        payload = m.export_bundle()
        for kwargs in (dict(catalog=replace(CATALOG, version="2"), protected=("guard",)),
                       dict(catalog=CATALOG), dict(protected=("guard",))):
            with self.assertRaisesRegex(ValueError, "policy mismatch"):
                OperationActivationManager.restore_bundle(base(), payload, {}, **kwargs)
        with self.assertRaisesRegex(ValueError, "local replay"):
            restore(payload, {"v1": (proposal(), difference, rows())})
        payload["history"][0]["gains"][0] = 9
        with self.assertRaisesRegex(ValueError, "history mismatch"):
            restore(payload)

    def test_two_levels_replay_and_parent_withdrawal_cascades(self):
        m = manager()
        first = proposal()
        valid = rows(guard=3)
        m.activate(m.trial(first, difference, valid), difference, version="v1")
        trigger = replace(TRIGGER, goal="share")
        second = next(t.candidate for t in generate_candidates(
            [trigger], dict(FIELDS, net=NET), CATALOG, PARTS) if t.candidate.template == "ratio")
        materials = {p: {p.source: ({"x": 4, "y": 2, "guard": 2}, 0.5)} for p in PARTS}
        passed = m.trial(second, ratio, materials, parent="v1")
        m.activate(passed, ratio, parent="v1", version="v2")
        registry = {"v1": (first, difference, valid), "v2": (second, ratio, materials)}
        replay = restore(m.export_bundle(), registry)
        self.assertEqual(replay.active_domain("v2").run(
            Task("x", ("share",)), {"x": 8, "y": 6}).answers, {"share": 0.25})
        replay.withdraw("v1", reason="superseded")
        archived = restore(replay.export_bundle(), registry)
        self.assertEqual(archived.status_of("v2"), "withdrawn")
        self.assertIn(second.key, archived.resolve("v2").rules)
        with self.assertRaises(ValueError):
            archived.active_domain("v2")
