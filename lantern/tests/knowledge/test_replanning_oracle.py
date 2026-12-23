"""Check dynamic selection by replaying every single withdrawal on every subset."""

from itertools import combinations, product
import unittest

from lantern.framework.knowledge.planning import DependencyPath, _replan


GOALS = ("y", "x")  # Request order deliberately differs from lexical and route order.
COSTS = {"a": 1, "b": 1, "c": 2, "d": 1}
# a and b are copies. The two goals share an intermediate edge, and the
# first two routes to x have the same readings but different derivations.
PATHS = (
    DependencyPath("x", ("a",), ("mid@2", "x@1"), ("parse", "scale"), ("log",)),
    DependencyPath("x", ("a",), ("direct@1",), ("manual",), ("log",)),
    DependencyPath("x", ("b",), ("b@1",), ("scale",), ("log",)),
    DependencyPath("x", ("c", "d"), ("join@1",), ("manual",), ("table", "meter")),
    DependencyPath("y", ("a",), ("mid@2", "y@1"), ("parse", "check"), ("log",)),
    DependencyPath("y", ("b", "c"), ("pair@1",), ("check",), ("log", "table")),
    DependencyPath("y", ("d",), ("d@1",), ("scale",), ("meter",)),
)
FIELDS = {"observation": "observations", "edge": "edges",
          "principle": "principles", "source": "sources"}


def _subsets(keys):
    for size in range(len(keys) + 1):
        yield from combinations(keys, size)


def _enumerate(known, unavailable, blocked):
    live = [p for p in PATHS if unavailable.isdisjoint(p.observations) and blocked.isdisjoint(p.edges)]
    targets = {p.goal for p in live}
    events = {(kind, key) for p in live for kind, field in FIELDS.items() for key in getattr(p, field)}
    # Simulate the removal itself, without intersecting dependency sets or
    # restricting candidate subsets to unions of complete paths.
    survivors = {e: [p for p in live if e[1] not in getattr(p, FIELDS[e[0]])] for e in events}
    reference = {e: {p.goal for p in paths} for e, paths in survivors.items()}
    options = []
    for extra in _subsets(sorted(COSTS.keys() - known - unavailable)):
        reads = known.union(extra)
        if not targets or {p.goal for p in live if reads.issuperset(p.observations)} != targets:
            continue
        losses, penalties = {}, []
        for event, paths in survivors.items():
            retained = {p.goal for p in paths if reads.issuperset(p.observations)}
            if retained != targets:
                losses[event] = tuple(sorted(targets - retained))
            penalties.append(len(reference[event] - retained))
        price = sum(COSTS[k] for k in extra)
        options.append(((max(penalties), sum(penalties), price, len(extra), extra), losses))
    return targets, options


class ReplanningOracleTests(unittest.TestCase):
    def test_every_observation_state_blockage_and_remaining_budget(self):
        checked = 0
        for state in product(("known", "unavailable", "unread"), repeat=len(COSTS)):
            known = {k for k, s in zip(COSTS, state) if s == "known"}
            unavailable = {k for k, s in zip(COSTS, state) if s == "unavailable"}
            for edges in _subsets(("mid@2", "direct@1", "d@1")):
                blocked = set(edges)
                targets, options = _enumerate(known, unavailable, blocked)
                baseline = min((s[2:] for s, _ in options), default=None)
                preserving = min((s[2:] for s, _ in options if not s[1]), default=None)
                for budget in (*range(sum(COSTS.values()) + 1), None):
                    actual = _replan(PATHS, GOALS, COSTS, budget, 100, known=known,
                                     unavailable=unavailable, blocked=blocked)
                    case = (state, edges, budget)
                    self.assertEqual(actual.reachable, tuple(g for g in GOALS if g in targets), case)
                    self.assertEqual(actual.unreachable, tuple(g for g in GOALS if g not in targets), case)
                    for plan, expected in ((actual.baseline, baseline), (actual.preserving, preserving)):
                        self.assertEqual(plan and (plan.cost, len(plan.axes), plan.axes), expected, case)
                    allowed = [item for item in options if budget is None or item[0][2] <= budget]
                    choice = actual.selected
                    if not allowed:
                        status = "insufficient_budget" if targets else "unreachable"
                        self.assertEqual(actual.status, status, case)
                        self.assertIsNone(choice, case)
                    else:
                        self.assertEqual(actual.status, "ready", case)
                        score, losses = min(allowed, key=lambda pair: pair[0])
                        self.assertIsNotNone(choice, case)
                        self.assertEqual((choice.worst_extra, choice.total_extra, choice.cost,
                                          len(choice.axes), choice.axes), score, case)
                        self.assertEqual({(w.kind, w.key): w.lost_goals for w in choice.losses},
                                         losses, case)
                    checked += 1
        self.assertEqual(checked, 4536)
