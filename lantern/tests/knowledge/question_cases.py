"""Reproducible finite CLIS trials. Only synthetic, in-memory test fixtures."""

from collections import Counter, defaultdict
from itertools import product

from lantern import Axis, Limits, Principle, ProjectionRequest, Rule
from lantern.framework import Observation
from lantern.framework.knowledge import Binding, CLISGraph, Concept, Confirmation, Edge, StopPolicy


SCOPE = "同一事件的合成编码"
BITS = (0, 1)
MODES = ("paths", "cost", "contrast", "budget")
BUDGETS = (3, 5, 7)


def binding(key, inputs, derive, *, pure=True):
    principle = Principle(key, "测试", "核对编码", "输入齐全", "编码一致", "编码不一致", SCOPE)
    rule = Rule(key, inputs, "goal", "编码是什么", principle, derive, lambda x, y: y == derive(x))
    return Binding(SCOPE, "映射", rule, pure=pure)


def graph_for(*bindings):
    graph = CLISGraph(bindings=bindings, review=lambda change: Confirmation("test-only", change.digest))
    edges = tuple(Edge(item.rule.key, item.rule.inputs[0], "goal", "映射", "查表", SCOPE, "核对同一事件",
                       "同类编码", "原表有误", "对照原件", SCOPE, 1, rule=item.rule.key)
                  for item in bindings)
    edges += tuple(Edge(item.rule.key + "_" + k, k, "goal", "协同", "联合解码还需此字段",
                        SCOPE, "核对联合输入", "同类编码", "缺少字段", "对照原件", SCOPE, 1)
                   for item in bindings for k in item.rule.inputs[1:])
    nodes = sorted({"goal"} | {k for b in bindings for k in b.rule.inputs})
    graph.add(nodes=tuple(Concept(k, k, "合成字段", SCOPE, 1) for k in nodes), edges=edges)
    return graph


def request(costs, budget, rounds=12):
    return ProjectionRequest(SCOPE, ("goal",), axes=tuple(Axis(k, k, c) for k, c in costs.items()),
                             limits=Limits(review="available", read_budget=budget, rounds=rounds))


def run(graph, task, values, policy, *, plan=None, adaptive=False):
    def read(_task, axis):
        value = values[axis.key]
        return Observation("unknown") if value is None else Observation("known", value, axis.key)

    return graph.project(task, context=SCOPE, reader=read, stopping=policy, plan=plan, adaptive=adaptive)


def paired(single, joint, budget):
    graph = graph_for(binding("anchor", ("a",), lambda v: v["a"]),
                      binding("single", ("z",), lambda v: single[v["z"]]),
                      binding("joint", ("x", "y"), lambda v: joint[2*v["x"] + v["y"]]))
    task = request({"a": 1, "x": 1, "y": 3, "z": 2}, budget)
    plan = graph.plan(task, context=SCOPE, sources={axis.key: axis.key for axis in task.axes})

    def trial(mode, x, y, z, **options):
        policy = StopPolicy({k: BITS for k in "axyz"}, SCOPE, required=("a",), next_question=mode,
                            **options)
        return run(graph, task, dict(a=0, x=x, y=y, z=z), policy, plan=plan)

    return trial


def compare():
    # The independent verdict reads both truth tables, never the scheduler.
    report = defaultdict(Counter)
    for single, joint in product(product(BITS, repeat=2), product(BITS, repeat=4)):
        for budget in BUDGETS:
            trial = paired(single, joint, budget)
            for x, y, z in product(BITS, repeat=3):
                conflict = bool(single[z] or joint[2*x + y])
                for mode in MODES:
                    row = trial(mode, x, y, z)
                    result = row.response.result
                    scores = report[budget, mode]
                    scores[result.status] += 1
                    scores["spent"] += result.spent
                    scores["replays"] += sum(a.evaluated for a in row.stopping.attempts)
                    scores["states"] += sum(a.forecast.states for a in row.stopping.attempts if a.forecast)
                    scores["deferred_conflict"] += conflict and result.status == "read_limit"
                    correct = {"conflict": conflict and not result.answers,
                               "resolved": not conflict and result.answers == {"goal": 0},
                               "read_limit": budget < 7 and not result.answers}
                    if not correct.get(result.status) or row.comparison.read_order[0] != "a":
                        raise AssertionError((single, joint, budget, x, y, z, mode, result))
    return report


if __name__ == "__main__":
    for key, counts in compare().items():
        print(key, dict(counts))
