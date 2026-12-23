"""Synthetic CLIS walkthrough. Preview only unless a human reviews each change."""

import argparse
from dataclasses import replace
import json
import sys

from lantern import Axis, JsonStateStore, Principle, ProjectionRequest, Rule
from lantern.framework import Observation
from lantern.framework.knowledge import Behavior, Binding, CLISGraph, Concept, Confirmation, Edge
from . import clis_selection


SCOPE = "同一时刻的三台二值设备，至多一台报错"
SOURCE = "合成示例的测量约定"


def _binary(value):
    return type(value) is int and value in (0, 1)


def bindings():
    initial = Rule(
        "use_designated", ("log", "a"), "truth", "本次被指名的甲表读数是多少？",
        Principle("designation", "测量", "日志点名的设备可靠", "本次点名甲",
                  "开关值等于甲表值", "独立复测与甲表相反", SOURCE),
        lambda x: x["a"], lambda x, y: x["a"] == y,
        applies=lambda x: x["log"] == "甲" and _binary(x["a"]),
    )
    majority = Rule(
        "count_agreement", ("a", "b", "c"), "truth", "至少两台一致的读数是什么？",
        Principle("agreement", "测量", SCOPE, "三台测同一开关",
                  "至少两台正确", "独立复测与多数相反", SOURCE),
        lambda x: int(sum(x.values()) >= 2),
        lambda x, y: sum(v == y for v in x.values()) >= 2,
        applies=lambda x: all(_binary(v) for v in x.values()),
    )
    return tuple(Binding(SCOPE, "推演", rule) for rule in (initial, majority))


def drafts():
    nodes = (
        Concept("log", "核准日志", "日志点名的设备", SOURCE, 1),
        *(Concept(key, label + "表", label + "设备本次显示值", SOURCE, 1,
                   aliases=(label + "读数",), tags=("测量",))
          for key, label in zip("abc", "甲乙丙")),
        Concept("truth", "开关真值", "该时刻开关的实际状态", SOURCE, 1),
    )
    edges = (
        Edge("locate", "log", "a", "映射", "点名甲时定位到甲表", SCOPE,
             "核对设备编号与时刻", "按标识找对应原件", "设备同名或时间不同",
             "对照原件上的编号和时间", SOURCE, 1),
        Edge("infer", "a", "truth", "推演", "假设被点名的甲表可靠", SCOPE,
             "核对点名后读取甲表", "由核准记录选择测量通道", "核准程序可能失效",
             "对同一时刻的开关作独立复测", SOURCE, 0.8, rule="use_designated"),
        *(Edge("compare_" + key, key, "truth", "协同", label + "表可参加交叉核查", SCOPE,
               "与另一台设备比较", "以多路测量识别单点故障", "设备可能共同出错",
               "核查是否独立测量同一开关", SOURCE, 0.8)
          for key, label in zip("bc", "乙丙")),
    )
    return nodes, edges


def observe(_task, axis):
    readings = {"log": ("核准日志", "甲"), "a": ("甲表", 0), "b": ("乙表", 1), "c": ("丙表", 1)}
    source, value = readings[axis.key]
    return Observation("known", value, source, f"{source}记录为{value}。")


def request():
    return ProjectionRequest(
        subject="合成开关测量", goals=("truth",),
        axes=(Axis("log", "本次核准日志点名谁？"),
              *(Axis(key, label + "表本次显示什么值？") for key, label in zip("abc", "甲乙丙"))),
    )


def replacement(edge):
    return replace(edge, rule="count_agreement", explanation="由三台设备中至少两台的一致读数确定真值",
                   operation="对照三台设备的原始读数", transfer="有单点故障上限时使用一致性核查",
                   boundary="两台以上可能同时报错时不能据此推断", source="合成示例的故障上限与复测记录")


def _human_review(change):
    print(json.dumps(change.to_dict(), ensure_ascii=False, indent=2))
    print("请核对操作、迁移、结构、反例和修订依据。以下确认仅用于本次合成演示。")
    reviewer = input("复核人姓名或编号，留空取消 ").strip()
    phrase = "确认 " + change.digest[:12]
    if reviewer and input(f"同意整份变更请输入「{phrase}」 ") == phrase:
        return Confirmation(reviewer, change.digest)
    return None


def _revise(graph, edge):
    trial = graph.project(request(), context=SCOPE, reader=observe)
    evidence = Behavior(trial.response.projection_id, "truth", "在合成场景中独立复测", 1, "独立复测单")
    report = trial.check(evidence)
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    revision = trial.correct(replacement(edge))
    print(revision.correction)
    updated = graph.project(request(), context=SCOPE, reader=observe)
    print(f"合成示例复算，原判断 {report.predicted}，新判断 {updated.response.result.answers['truth']}。")
    print(graph.to_dot())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", action="store_true", help="逐次人工审阅合成示例的变更")
    parser.add_argument("--selection", action="store_true", help="演示选轴、动态重规划、停止检查、预算内追问和试算复用")
    parser.add_argument("--archive", metavar="DIR", help="仅在人工确认后保存审计文件")
    args = parser.parse_args()
    if args.archive and not args.review:
        parser.error("--archive requires --review")
    if args.review and not sys.stdin.isatty():
        parser.error("interactive review requires a terminal")
    registry = clis_selection.bindings() if args.selection else bindings()
    graph = CLISGraph(review=_human_review if args.review else None, bindings=registry)
    nodes, edges = clis_selection.drafts() if args.selection else drafts()
    if not args.review:
        print(json.dumps(graph.preview(nodes=nodes, edges=edges).to_dict(), ensure_ascii=False, indent=2))
        print("候选预览，尚未确认，未写入关系网。")
        return
    try:
        graph.add(nodes=nodes, edges=edges)
        if args.selection:
            clis_selection.run(graph)
        else:
            _revise(graph, edges[1])
    except (PermissionError, EOFError):
        print(f"确认中止，当前已确认版本数为 {graph.version}。")
    if graph.version and args.archive:
        print(graph.save(JsonStateStore(args.archive), "clis-" + graph.digest))


if __name__ == "__main__":
    main()
