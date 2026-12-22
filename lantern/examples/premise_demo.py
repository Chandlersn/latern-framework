"""Two box counts and one independent book count. Offline unless --live is passed."""

import argparse
from dataclasses import replace
from datetime import datetime
import json

from lantern.framework import (AgnesClient, AgnesError, Axis, Field, Lantern, Observation, Operator,
                        Premise, PremiseRequirement, Principle, Task, TextReader)


ORIGINS = {"desk_a": "record_a", "desk_b": "record_b", "inventory_c": "record_c"}


def full_box(task):
    return Premise("full_box", "每箱恰好 12 册且没有散册", uses=("pack",),
                   bypasses=("count",), scope=task.subject)


def build():
    """Require two sources for the number of books in one fictional shipment."""
    subject = "示例图书批次 C"
    axes = (Axis("a", "甲数到几箱？", 1), Axis("b", "乙数到几箱？", 1),
            Axis("c", "丙逐册清点了多少册？", 2))
    boxes = Field("箱", "boxes", subject)
    fields = {"a": boxes, "b": boxes, "c": Field("册", "counted", subject)}
    pack = Principle("pack", "整数乘法", "每箱恰好 12 册且没有散册", "同一批次",
                     "册数等于箱数乘以 12", "独立逐册清点的结果不符", "示例批次装箱约定")
    count = Principle("count", "直接计数", "逐册清点无遗漏、无重复", "同一批次",
                      "册数等于逐册实点数", "独立复点的结果不符", "示例批次清点约定")
    operators = (
        Operator("pack", (("boxes", "箱"),), ("books", "册"), "按箱数换算有多少册？",
                 pack, lambda v: v[0] * 12, lambda v, n: divmod(n, 12) == (v[0], 0)),
        Operator("count", (("counted", "册"),), ("books", "册"), "按逐册清点有多少册？",
                 count, lambda v: v[0], lambda v, n: n == v[0]),
    )
    app = Lantern.from_types(axes, fields, operators, {"books": Field("册", "books", subject)},
                             version="premise-demo")
    return app, Task(subject, ("books",), confirm=("books",))


def reader_for(count):
    """Use 132 for agreement, 130 for conflict, or None for a missing count."""
    readings = {
        "a": Observation("known", 11, "desk_a", "甲清点了 11 箱。"),
        "b": Observation("known", 11, "desk_b", "乙清点了 11 箱。"),
        "c": (Observation("unknown") if count is None else
              Observation("known", count, "inventory_c", f"丙逐册清点了 {count} 册。")),
    }

    def read(task, axis):
        return readings[axis.key]

    return read


def inspect(count=132):
    """Diagnose the actual selected proofs, without changing the selection."""
    app, task = build()
    out = app.evolve(task, reader=reader_for(count), strategy="minimal")
    if out.result is None:
        return out, None
    return out, out.diagnose(full_box(task), origins=ORIGINS)


def compare_preservation(client=None, *, progress=False):
    """Fix selection on agreement, then measure exposure to two separate revisions."""
    from lantern.studies.agnes_experiment import positive

    app, task = build()
    spec = full_box(task)
    keep = replace(task, preserve=(PremiseRequirement("books", spec),), origins=ORIGINS)
    calls = []

    def observe(key, source, sentence, expected, revision):
        if client is None:
            return Observation("known", expected, source, sentence)
        current = replace(task, revision=revision)
        docs = {source: f"{task.subject}。{sentence}"}
        reader = TextReader(current, docs, client, parsers={key: positive})
        axis = app.axes[key]
        prompt = axis.question + "仅摘录原文中的阿拉伯数字，value 不带单位或空格，quote 保留原文空格。"
        if progress:
            print("request", len(calls)+1, revision, key, flush=True)
        obs = reader(current, replace(axis, question=prompt))
        calls.append(client.last_total_tokens)
        if obs.status != "known" or obs.value != expected or obs.source != source:
            raise ValueError("摘录与虚构材料不符，停止对照")
        return obs

    base = {"a": observe("a", "desk_a", "甲清点了 11 箱。", 11, "1"),
            "b": observe("b", "desk_b", "乙清点了 11 箱。", 11, "1"),
            "c": observe("c", "inventory_c", "丙逐册清点了 132 册。", 132, "1")}
    plans = {}
    for label, question in (("default", task), ("cross_check", keep)):
        out = app.evolve(question, reader=lambda _, a: base[a.key], strategy="minimal")
        if out.stop != "resolved":
            raise ValueError("初始材料未通过核实")
        plan = out.reduction.plan
        plans[label] = dict(axes=plan.axes, cost=plan.cost, spent=out.spent,
                            checks=out.total_checks, books=out.result.answers["books"],
                            cross_check=out.diagnose(spec, origins=ORIGINS).after["books"].cross_check)

    # The revisions never participate in choosing either set. Under restricted
    # visibility, unselected records are unavailable. Full review is a control.
    revisions = {
        "recount": {**base, "c": observe("c", "inventory_c", "丙逐册清点了 130 册。", 130, "recount")},
        "boxes": {**base, "b": observe("b", "desk_b", "乙清点了 10 箱。", 10, "boxes")},
    }
    effects = {}
    for revision, records in revisions.items():
        revised = replace(task, revision=revision)
        effects[revision] = {}
        for label, plan in {**plans, "full": {"axes": tuple(app.axes)}}.items():
            visible = {k: records[k] for k in plan["axes"]}
            result = app.run(revised, reader=lambda _, a: visible.get(a.key, Observation("unknown")))
            effects[revision][label] = result.status
    return dict(plans=plans, revisions=effects, requests=len(calls), tokens=calls)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="使用 Agnes 摘录五条虚构记录，最多五次请求")
    args = parser.parse_args()
    if args.live:
        try:
            client = AgnesClient()
            print(datetime.now().astimezone().isoformat(timespec="seconds"), client.model, flush=True)
            print(json.dumps(compare_preservation(client, progress=True), ensure_ascii=False))
        except (AgnesError, ValueError) as exc:
            raise SystemExit(str(exc)) from None
        except TypeError:
            raise SystemExit("模型返回类型不符，停止对照。") from None
        return
    print("虚构批次 C · 甲乙分别数箱，丙逐册清点。停用前提仅作诊断。")
    for count in (132, None, 130):
        out, report = inspect(count)
        print(f"\n丙的记录为 {count if count is not None else '未知'}，运行状态 {out.stop}")
        if report is None:
            print("冲突，已撤回答案。")
            continue
        print(f"原答案 {out.result.answers['books']} 册，精简后保留 {out.reduction.plan.axes}")
        for label, snapshot in (("精简前", report.before), ("精简后", report.after)):
            finding = snapshot["books"]
            observed = [finding.paths[i].observations for i in finding.surviving]
            print(f"{label}停用装箱前提后，支持路径 {observed}，核实状态 {finding.status}")
        if report.lost_checks:
            print("精简失去了逐册清点这条独立核对路径。")
        if report.unavailable:
            print("丙的读数缺失，精简前也没有逐册清点的支持。")
    print("\n固定初始选证后，分别改变一份材料，只复查保留项，并与完整复查对照。")
    print(json.dumps(compare_preservation(), ensure_ascii=False))


if __name__ == "__main__":
    main()
