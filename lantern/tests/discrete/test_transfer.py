from collections import Counter
from dataclasses import replace
from fractions import Fraction
from itertools import product
from unittest import TestCase

from lantern.studies.lever import LEVER
from lantern.discrete.packing import pack
from lantern.discrete.reprojection import Partition, Question, Reprojection
from lantern.discrete.threshold import THRESHOLD, derive, validate_boundaries
from lantern.studies.transfer_study import FIELDS, GOALS, WEIGHTS, compile_questions, fit, partitions, run


def facts(*values):
    return dict(zip(FIELDS, values))


class TransferTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parts = partitions()
        cls.train = cls.parts["train"]
        cls.dev = cls.parts["validation"]
        cls.engine, cls.trial, cls.conflicts, cls.trials = fit(cls.train, cls.dev)
        cls.point = facts(2, 3, 3)
        cls.token = cls.engine.encode(cls.point, WEIGHTS)

    def test_holdout_and_trigger(self):
        self.assertEqual([len(v) for v in self.parts.values()], [225, 75, 75, 250])
        self.assertEqual(len({r.uid for rows in self.parts.values() for r in rows}), 625)
        self.assertTrue(all(r.fields["右重"] in (1, 3, 5) for r in self.train + self.dev))
        self.assertTrue(all(r.fields["右重"] in (2, 4) for r in self.parts["new_right"]))
        self.assertEqual((self.conflicts["setups"], self.conflicts["pairs"]), (75, 718))
        one_setup = [r for r in self.train if all(r.fields[k] == 1 for k in FIELDS)]
        with self.assertRaises(ValueError):
            fit(one_setup, self.dev)

    def test_only_licensed_relationships(self):
        restricted = replace(LEVER, links={"order": LEVER.links["order"]})
        self.assertEqual([b.expression for b in derive(restricted, "右重")], ["左重"])
        self.assertFalse(tuple(derive(replace(LEVER, links={}), "右重")))
        rejected, accepted = self.trials
        self.assertEqual(rejected.training, (158, 225))
        self.assertEqual(rejected.validation, (57, 75))
        with self.assertRaises(ValueError):
            compile_questions(rejected)
        self.assertEqual(accepted.labels, ("L", "B", "R"))
        self.assertEqual(accepted.support, (102, 21, 102))
        self.assertEqual(accepted.boundary.value(facts(2, 4, 3)), Fraction(8, 3))
        with self.assertRaises(ValueError):
            accepted.boundary.value(facts(2, 3, 0))

    def test_no_overlap_or_missing_branches(self):
        with self.assertRaises(ValueError):
            validate_boundaries(self.train, self.train[:1], LEVER, "右重")
        no_balance = [r for r in self.train if r.label != "B"]
        candidates = validate_boundaries(no_balance, [r for r in self.dev if r.label != "B"],
                                         LEVER, "右重")
        self.assertFalse(any(t.accepted for t in candidates))
        wrong = replace(self.dev[0], label="R" if self.dev[0].label == "L" else "L")
        with self.assertRaises(ValueError):
            fit(self.train, [wrong, *self.dev[1:]])

    def test_acquisition_stops_before_reading_redundant_information(self):
        acquired = self.engine.acquire(("3",), {"左重": 5, "左距": 5}.__getitem__)
        self.assertEqual(len(acquired.trace), 2)
        self.assertEqual(self.engine.ask(acquired.summary, "3", self.fail).conclusion, "L")
        self.assertIsNone(self.engine.acquire(WEIGHTS, self.fail, budget=0).summary)
        self.assertEqual(self.engine.acquire((), self.fail).summary.code, 0)

    def test_ambiguous_without_source_and_witnesses(self):
        answer = self.engine.ask(self.token, "move")
        self.assertEqual(answer.status, "needs_source")
        self.assertIsNone(answer.conclusion)
        self.assertEqual(answer.summary, self.token)
        self.assertEqual({o.label: o.count for o in answer.before.outcomes},
                         {"L": 4, "B": 2, "R": 5})
        for o in answer.before.outcomes:
            point = dict(o.example)
            self.assertEqual(self.engine.encode(point, WEIGHTS), self.token)
            self.assertEqual(self.engine.audit(self.token, "move", point).conclusion, o.label)

    def test_one_old_code_three_new_answers_and_forgetting(self):
        for arm, label in ((1, "R"), (3, "B"), (4, "L")):
            d = facts(2, arm, arm)
            self.assertEqual(self.engine.encode(d, WEIGHTS), self.token)
            self.assertEqual(self.engine.ask(self.token, "2", self.fail).conclusion, "B")
            answer = self.engine.ask(self.token, "move", {"右距": arm}.__getitem__, budget=1)
            self.assertEqual((answer.conclusion, answer.trace), (label, (("右距", arm),)))
            self.assertEqual(answer.summary, self.engine.encode(d, GOALS))
            self.assertEqual(self.engine.ask(answer.summary, "move", self.fail).conclusion, label)
            self.assertEqual(self.engine.retain(answer.summary, WEIGHTS), self.token)
        with self.assertRaises(ValueError):
            self.engine.retain(self.token, GOALS)

    def test_blocked_observation_never_updates_the_summary(self):
        for value, status in ((None, "unknown"), (6, "outside"), (True, "outside")):
            ans = self.engine.ask(self.token, "move", lambda _: value)
            self.assertEqual((ans.status, ans.conclusion, ans.summary), (status, None, self.token))
        self.assertEqual(self.engine.ask(self.token, "move", self.fail, budget=0).status, "budget")
        old = self.engine.encode(facts(1, 3, 2), WEIGHTS)
        self.assertEqual(self.engine.audit(old, "move", facts(4, 4, 4)).status, "conflict")
        ans = self.engine.ask(old, "move", lambda _: 4)
        self.assertEqual((ans.status, ans.conclusion, ans.summary), ("conflict", None, old))

    def test_invalid_policy_and_code(self):
        self.engine.ask(self.token, "move")
        for bad in (replace(self.token, version="changed"), replace(self.token, code=-1),
                    replace(self.token, code=11), replace(self.token, code=True),
                    replace(self.token, code=1.0)):
            with self.assertRaises(ValueError):
                self.engine.ask(bad, "move")
            with self.assertRaises(ValueError):
                self.engine.audit(bad, "move")
        with self.assertRaises(KeyError):
            self.engine.ask(self.token, "unregistered")
        with self.assertRaises(ValueError):
            self.engine.ask(self.token, "move", budget=-1)
        with self.assertRaises(ValueError):
            Reprojection("v", {"x": (1, 2)}, {"a": Question("题目", None, lambda _: "L")})

    def test_appending_questions_preserves_old_meanings(self):
        with self.assertRaises(ValueError):
            self.engine.extend({"3": self.engine.questions["move"]})
        extra = self.engine.extend({"copy": self.engine.questions["2"]})
        self.assertEqual(extra.encode(self.point, WEIGHTS), self.token)
        self.assertEqual(extra.ask(self.token, "copy").conclusion, "B")
        values = {"output": "L"}
        changing = Reprojection("v", {"x": [1, 2]}, {
            "a": Question("题目", THRESHOLD, lambda _: values["output"])})
        values["output"] = "R"
        with self.assertRaises(ValueError):
            changing.extend({"b": Question("题目", THRESHOLD, lambda _: "L")})


class CompressionTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report, cls.data = run()

    def test_frontier_and_state_counts(self):
        self.assertEqual([(x["bits"], x["answered"]) for x in self.report["frontier"]],
                         [(0, 0), (2, 393), (3, 600), (4, 714), (5, 750)])
        expected = {"one": (3, 393), "odd": (7, 600), "five": (11, 658),
                    "exact": (44, 699), "six": (21, 750), "menu": (16, 714), "packed": (16, 725)}
        for name, (states, direct) in expected.items():
            m = self.report["summaries"][name]
            self.assertEqual((m["states"], m["coverage"]), (states, direct))
            self.assertEqual(sum(q["direct"] for q in m["by_goal"].values()), direct)
            self.assertTrue(all(q["correct"] == 125 for q in m["by_goal"].values()))
        for result in self.report["scores"].values():
            self.assertEqual(result["correct"], result["total"])

    def test_replay_and_unanimous_stopping(self):
        self.assertEqual(len(self.data), 125)
        reads = Counter()
        for entries in self.data.values():
            for name, entry in entries.items():
                for query in entry["queries"].values():
                    if name == "packed":
                        reads[len(query["trace"])] += 1
                    self.assertEqual(len(query["possible"]), len(query["trace"]) + 1)
                    self.assertTrue(all(len(s) > 1 for s in query["possible"][:-1]))
                    self.assertEqual(query["possible"][-1], [query["answer"]])
        self.assertEqual(reads, {0: 725, 1: 21, 2: 4})

    def test_updating_old_summaries_has_a_cost(self):
        update = self.report["extension"]
        self.assertEqual(update["upgrades_by_reads"], {0: 59, 1: 52, 2: 14})
        self.assertEqual(update["after_answer"], {"recall": 121, "recheck": 4,
                                                  "first_reads": 84, "recoding_reads": 0})
        for name, states, direct, reads in (("six", 21, 55, 84), ("adjusted", 32, 121, 4),
                                             ("seven", 34, 125, 0)):
            m = update["summaries"][name]
            self.assertEqual((m["states"], m["coverage"]), (states, direct+750))
            self.assertEqual(m["by_goal"]["left"], {"direct": direct, "reads": reads, "correct": 125})
        self.assertEqual(sum(len(d["adjusted"]["migration"]) for d in self.data.values()), 80)

    def test_merge_search_matches_independent_brute_force(self):
        signatures = (("a", "x"), ("a", "y"), ("b", "y"), ("c", "y"), ("c", "z"), ("a", "z"))
        for weights in ((1, 1, 1, 1, 1, 1), (1, 3, 2, 1, 5, 2)):
            groups = tuple(tuple((i, k) for k in range(w)) for i, w in enumerate(weights))
            book = Partition(("first", "second"), signatures, groups)

            def cost(codes):
                return sum(w for i, w in enumerate(weights) for col in range(2)
                           if any(codes[j] == codes[i] and s[col] != signatures[i][col]
                                  for j, s in enumerate(signatures)))

            for capacity in range(1, 5):
                best = min(map(cost, product(range(capacity), repeat=len(groups))))
                result = pack(book, capacity)
                self.assertEqual(result.loss, best)
                self.assertEqual(len(result.groups), capacity)
                self.assertEqual(sorted(i for g in result.groups for i in g), list(range(6)))
            self.assertEqual(pack(book, 7).loss, 0)
            with self.assertRaises(ValueError):
                pack(book, 0)
