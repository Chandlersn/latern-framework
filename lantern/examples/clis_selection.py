"""Synthetic selection exercise for clis_demo --selection. No approval channel here."""

from dataclasses import replace

from lantern import Axis, Limits, Principle, ProjectionRequest, Rule
from lantern.framework import Observation
from lantern.framework.knowledge import Binding, Concept, Edge, StopPolicy


SCOPE = "同一开关同一时刻，编码表和手写记录待核对"
SOURCES = {"a": "日志甲栏", "b": "日志乙栏", "c": "独立表丙栏"}
ORIGINS = {"日志甲栏": "值班日志", "日志乙栏": "值班日志", "独立表丙栏": "独立表"}
SPEC = "合成演示的记录规范"


def request():
    axes = (Axis("a", "日志甲栏的编码是多少？"), Axis("b", "乙栏手写了什么状态？", 2),
            Axis("c", "独立表丙栏的编码是多少？", 2))
    return ProjectionRequest("合成开关记录", ("truth",), axes=axes)


def bindings():
    def bind(key):
        codes = {"开": 1, "关": 0} if key == "b" else {"I": 1, "O": 0}
        meaning = "按手写状态取值" if key == "b" else "按设备编码表取值"
        principle = Principle("manual" if key == "b" else "code", "测量", meaning, SCOPE,
                              "记录能还原开关状态", "独立复测与记录不同", SPEC)
        rule = Rule("read_" + key, (key,), "truth", "还原后的状态是什么？", principle,
                    lambda x: codes[x[key]], lambda x, y: codes[x[key]] == y,
                    applies=lambda x: x[key] in codes)
        return Binding(SCOPE, "映射", rule, pure=True)

    return tuple(bind(k) for k in "abc")


def drafts():
    nodes = tuple(Concept(k, v, "记录该时刻开关状态的字段", SPEC, 1) for k, v in SOURCES.items())
    truth = Concept("truth", "开关状态", "同一时刻是否开启，开为 1，关为 0", SPEC, 1)
    edges = tuple(Edge(k + "_map", k, "truth", "映射", reading.rule.principle.premise, SCOPE,
                       "先核对设备、时刻和记录格式", "对照其他同格式记录", "记录格式改变或记错时失效",
                       "查不同来源的独立测量", SPEC, 0.8, rule=reading.rule.key)
                  for k, reading in zip("abc", bindings()))
    return (*nodes, truth), edges


def observe(_task, axis):
    value = {"a": "I", "b": "开", "c": "I"}[axis.key]
    return Observation("known", value, SOURCES[axis.key], f"{SOURCES[axis.key]}记为{value}。")


def run(graph):
    task = request()
    plan = graph.plan(task, context=SCOPE, sources=SOURCES, origins=ORIGINS)
    for title, choice in (("仅求可达", plan.baseline), ("保留单项撤回能力", plan.preserving)):
        print(f"{title}，建议轴 {choice.axes}，费用 {choice.cost}。")
    print("下面仍核对所有可用路径，建议只影响读取顺序。")
    for title, hint in (("默认", None), ("采用建议", plan)):
        result = graph.project(task, context=SCOPE, reader=observe, plan=hint).response.result
        order = [k for cycle in result.cycles for k in cycle.observed]
        print(f"{title}，读取顺序 {order}，总费用 {result.spent}，"
              f"状态 {result.status}，结果 {dict(result.answers)}。")

    def missing_b(task, axis):
        return Observation("unknown") if axis.key == "b" else observe(task, axis)

    detour = graph.project(task, context=SCOPE, reader=missing_b, plan=plan)
    print(f"模拟乙栏缺失，改查 {detour.comparison.additional}，结果 {dict(detour.response.result.answers)}。")
    for loss in detour.comparison.new_losses:
        print(f"若再撤回 {loss.kind} {loss.key}，目标 {loss.lost_goals} 将失去全部已记录支持路径。")

    print("再比较甲乙丙费用为 2、3、1，预算为 4，丙缺失的情形。")
    axes = tuple(replace(axis, cost=cost) for axis, cost in zip(task.axes, (2, 3, 1)))

    def missing_c(task, axis):
        return Observation("unknown") if axis.key == "c" else observe(task, axis)

    for review in ("available", "all"):
        case = replace(task, axes=axes, limits=Limits(read_budget=4, review=review))
        first = graph.plan(case, context=SCOPE, sources=SOURCES, origins=ORIGINS)
        for adaptive in (False, True):
            trial = graph.project(case, context=SCOPE, reader=missing_c, plan=first, adaptive=adaptive)
            result, report = trial.response.result, trial.comparison
            label = "动态" if adaptive else "固定"
            pending = tuple(sorted({k for path in report.pending_checks for k in path.missing}))
            print(f"{review} {label}，顺序 {report.read_order}，总费用 {result.spent}，"
                  f"状态 {result.status}，结果 {dict(result.answers)}，待查 {pending}。")
            for step in report.replans:
                print(f"  第 {step.after_cycle} 轮后，已花 {step.spent}，剩余 {step.remaining}，"
                      f"失效读数 {step.unavailable}，建议新增 {step.plan.selected.axes}。")

    print("停止对照。假设合成日志乙栏只记录开机事件，也可能缺失。丙栏仍缺失。")
    case = replace(task, axes=axes, limits=Limits(read_budget=6, review="available"))
    plan = graph.plan(case, context=SCOPE, sources=SOURCES, origins=ORIGINS)
    policy = StopPolicy({"a": ("I", "O"), "b": ("开", None), "c": ("I", "O", None)},
                        basis="本组合成日志只写开机事件")
    for code in ("I", "O"):
        def event_log(task, axis):
            if axis.key == "a":
                return Observation("known", code, SOURCES["a"], f"甲栏为{code}")
            return missing_c(task, axis)

        trial = graph.project(case, context=SCOPE, reader=event_log, plan=plan,
                              adaptive=True, stopping=policy)
        decision = trial.stopping.attempts[0]
        print(f"甲栏为 {code}，停止检查 {decision.status}，读取 {trial.comparison.read_order}，"
              f"支出 {trial.comparison.spent}，实际结果 {trial.response.result.status}。")

    print("追问对照。甲为必查项，乙只记录开机，丙记录开或关，乙丙均可能缺失。费用为 1、2、3，预算为 4。")
    axes = tuple(replace(axis, cost=cost) for axis, cost in zip(task.axes, (1, 2, 3)))
    case = replace(task, axes=axes, limits=Limits(read_budget=4, review="available"))
    plan = graph.plan(case, context=SCOPE, sources=SOURCES, origins=ORIGINS)
    for mode in ("paths", "cost", "contrast", "budget"):
        strategy = replace(policy, required=("a",), next_question=mode)
        trial = graph.project(case, context=SCOPE, reader=observe, plan=plan,
                              adaptive=True, stopping=strategy)
        replayed = sum(attempt.evaluated for attempt in trial.stopping.attempts)
        print(f"追问 {mode}，读取 {trial.comparison.read_order}，支出 {trial.comparison.spent}，"
              f"本地试算 {replayed} 次，结果 {trial.response.result.status}。")

    print("仍按预算追问，把整次投影的新试算额度收紧到 6 次。")
    for reuse in (False, True):
        strategy = replace(policy, required=("a",), next_question="budget", max_cases=6, reuse_cases=reuse)
        trial = graph.project(case, context=SCOPE, reader=observe, plan=plan,
                              adaptive=True, stopping=strategy)
        fresh = sum(a.evaluated for a in trial.stopping.attempts)
        hits = sum(a.reused for a in trial.stopping.attempts)
        print(f"实际读取 {trial.comparison.read_order}，新试算 {fresh} 次，复用 {hits} 次，"
              f"结果 {trial.response.result.status}。")
