"""Run the same fictional transfer through Agnes directly and through Lantern."""

import argparse
from collections import Counter
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import re
import sys
from time import monotonic, sleep

from .framework import (AgnesClient, AgnesError, Axis, Field, Lantern, Limits, ModelProposer,
                        Operator, Principle, Task, TextReader)
from .framework.agnes import AgnesOutputError


SUBJECT = "图书调拨批次 R17"
ARMS = {
    "read_greedy": ("greedy", None),
    "read_joint": ("joint", None),
    "read_only": ("adaptive", None),
    "greedy": ("greedy", "rank"),
    "joint": ("joint", "rank"),
    "adaptive": ("adaptive", "rank"),
    "default": ("adaptive", "propose"),
}
QUESTIONS = {
    "receipt": "接收台实际签收了多少册？不要提取计划数。",
    "scan": "复核组独立扫描后有多少个有效条码？",
    "boxes": "仓库封签记录中最终签收的整箱数量是多少？",
    "rows": "当前批次的归档表每页可填多少行？其他批次的行数不能代用。",
    "planned": "签收簿里本批次原计划调拨多少册？请提取计划数，排除实际签收数。",
}
UNITS = {"receipt": "册", "scan": "个", "boxes": "箱", "rows": "行/页",
         "books": "册", "pages": "页", "planned": "册", "scanned": "册", "shortfall": "册"}
POLICY = (
    "只处理 R17。接收台、复核组和仓库各自独立记录。每册对应一个有效条码，"
    "签收的每箱恰有 12 册，没有散册。实收册数至少需两处独立记录吻合，"
    "任一有效记录矛盾时两个答案都撤回。册数未核实时不能确定页数。"
    "实收不超过 60 册用 1 页简表，超过时每箱一行，按本批模板行数向上取整。"
    "模板缺失时不能借用其他批次的行数。"
)
DOCUMENTS = {
    "desk": "接收台签收簿。R16 实收 96 册。R17 计划 144 册，实际签收 132 册。",
    "review": "复核组独立扫描记录。R17 去重后有效条码 132 个。",
    "seal": "仓库封签记录。R17 最终签收整箱 11 箱，另有 1 箱未发出。",
    "form": "归档通知。R16 旧表每页可填 8 行。R17 新表每页可填 4 行。",
}
NEW_FORM = "归档补充通知。R16 每页仍可填 8 行。R17 采用新模板，每页可填 6 行。"
REVISED_DESK = "接收台复查后的签收簿。R16 实收 96 册。R17 计划 144 册，实际签收 120 册。"
SPLIT_SEAL = "仓库封签记录。R16 签收 8 箱。R17 东区签收 6 箱，西区签收 5 箱，最终签收合计 11 箱。"
CASES = {
    "complete": DOCUMENTS,
    "missing": {**DOCUMENTS, "form": "归档通知。R16 旧表每页可填 8 行。R17 新表行数待公布。"},
    "conflict": {**DOCUMENTS, "review": "复核组独立扫描记录。R17 去重后有效条码 120 个。"},
}
MAX_CALLS = 36
MODES = {
    "replay": (("read_greedy", "read_joint", "read_only"),),
    "evidence": (("direct", "read_greedy", "read_joint", "read_only"),),
    "rank": (("greedy", "joint", "adaptive"),),
}
MODES["full"] = (*MODES["evidence"], ("greedy", "joint", "adaptive", "default"))


def recorded_observations():
    """Read only the documented synthetic R17 observations, never model instructions."""
    report = Path(__file__).with_name("AGNES_EXPERIMENT.md").read_text(encoding="utf-8")
    block = report.split("~~~json\n", 1)[1].split("\n~~~", 1)[0]
    return json.loads(block)


def axis(role):
    return Axis(role, QUESTIONS[role] + "仅摘录 R17 的阿拉伯数字，未写明则返回 unknown。")


def domain(*, switching=False):
    def field(role):
        return Field(UNITS[role], role, SUBJECT)

    def method(key, inputs, output, condition, prediction, derive, verify, applies=lambda _: True):
        principle = Principle(key, "计数与整数运算", condition, condition, prediction,
                              "输入不符合条件或结果不满足上述关系", "本实验调拨与归档约定")
        return Operator(key, tuple((k, UNITS[k]) for k in inputs), (output, UNITS[output]),
                        f"能否用{condition}核查{prediction}？", principle, derive, verify, applies)

    ops = [
        method("signed", ("receipt",), "books", "签收簿的实收数", "实收册数等于签收数",
               lambda v: v[0], lambda v, y: y == v[0]),
        method("count", ("scan",), "books", "每册一个有效条码", "实收册数等于有效条码数",
               lambda v: v[0], lambda v, y: y == v[0]),
        method("pack", ("boxes",), "books", "整箱且每箱 12 册", "实收册数等于箱数乘 12",
               lambda v: v[0]*12, lambda v, y: divmod(y, 12) == (v[0], 0)),
        method("short", ("books",), "pages", "实收不超过 60 册", "简表只需一页",
               lambda _: 1, lambda v, y: v[0] <= 60 and y == 1, lambda v: v[0] <= 60),
        method("detail", ("boxes", "rows"), "pages", "超过 60 册且每箱占一行",
               "页数等于箱数除以每页行数向上取整", lambda v: (v[0]+v[1]-1)//v[1],
               lambda v, y: (y-1)*v[1] < v[0] <= y*v[1], lambda v: v[0]*12 > 60 and v[1] > 0),
    ]
    targets = ["books", "pages"]
    if switching:
        targets.extend(("scanned", "shortfall"))
        ops.extend((
            method("reviewed", ("scan",), "scanned", "每册对应一个有效条码",
                   "复核组的扫描册数等于去重后的有效条码数", lambda v: v[0], lambda v, y: y == v[0]),
            method("difference", ("planned", "scanned"), "shortfall", "同批次计划与扫描册数",
                   "差额加上扫描册数等于计划册数", lambda v: v[0]-v[1], lambda v, y: y+v[1] == v[0]),
        ))
    return Lantern.from_types([axis("receipt")], {"receipt": field("receipt")}, ops,
                              {k: field(k) for k in targets},
                              version="R17-switch" if switching else "R17-v1")


def positive(text):
    if not re.fullmatch(r"[1-9][0-9]{0,7}", text):
        raise ValueError("未摘录到单个正整数")
    return int(text)


class Session:
    """Reuse equal JSON prompts in memory. Observations include all documents."""

    def __init__(self, client, *, progress=False, readings=None, max_calls=MAX_CALLS):
        self.client = client
        self.progress = progress
        self.readings = readings
        self.max_calls = max_calls
        self.calls = Counter()
        self.tokens = []
        self.service_errors = []
        self.cache = {}
        self.invalid = set()
        self.requests = []
        self.retried = set()

    def __call__(self, request):
        key = json.dumps(request, ensure_ascii=False, sort_keys=True, allow_nan=False)
        self.requests.append(key)
        if key in self.cache:
            return self.cache[key]
        if self.readings is not None and request["operation"] == "observe":
            case = next((k for k, docs in CASES.items() if docs == request["documents"]), None)
            item = request["axis"]
            if case is None or item not in self.readings.get(case, {}):
                raise ValueError("回放记录缺少这一批次的观察，未请求模型")
            status, value, source, quote = self.readings[case][item]
            # Go through the original adapter again, including source and quote checks.
            self.cache[key] = dict(axis=item, status=status, source=source, quote=quote,
                                   value=None if value is None else str(value))
            return self.cache[key]
        if key in self.invalid:
            raise AgnesOutputError("同一请求的输出已两次未通过格式核查。")
        for attempt in range(2):
            if self.client is None or self.calls.total() >= self.max_calls:
                raise AgnesError("本次实验已达到模型请求上限。")
            self.calls[request["operation"]] += 1
            if self.progress:
                print("request", self.calls.total(), request["operation"], request.get("axis", ""),
                      flush=True)
            try:
                self.cache[key] = self.client(request)
            except AgnesOutputError:
                self.tokens.append(self.client.last_total_tokens)
                self.invalid.add(key)
                raise
            except AgnesError as exc:
                self.service_errors.append(exc.status)
                if attempt or self.calls.total() >= self.max_calls or exc.status not in (500, 502, 503, 504):
                    raise
                print("service retry", exc.status, flush=True)
                sleep(2)
                continue
            self.tokens.append(self.client.last_total_tokens)
            break
        return self.cache[key]

    def checked(self, callback, *args):
        """Allow one repeat on an invalid schema or citation, never on answer quality."""
        start = len(self.requests)
        try:
            return callback(*args)
        except (AgnesOutputError, ValueError, TypeError) as exc:
            if len(self.requests) != start + 1:
                raise
            key = self.requests[-1]
            if key in self.retried or (key not in self.cache and key not in self.invalid):
                raise
            self.retried.add(key)
            self.cache.pop(key, None)
            self.invalid.discard(key)
            op = json.loads(key)["operation"]
            print("retry", op, type(exc).__name__, str(exc)[:80], flush=True)
            return callback(*args)


def direct(session, documents):
    reply = session({
        "operation": "answer", "subject": SUBJECT, "documents": documents,
        "instruction": POLICY + "请直接给出实收册数 books 和归档页数 pages。"
                       "只返回这两个 JSON 字段。确定时用整数，无法确定或撤回时用 null。",
    })
    if set(reply) != {"books", "pages"} or any(
            v is not None and type(v) is not int for v in reply.values()):
        raise ValueError("直接回答的字段或类型无效")
    return reply


def _evolve(task, reader, strategy="adaptive", policy=None, propose=None):
    return domain().evolve(task, reader=reader, proposer=propose if policy else None,
                           limits=Limits(proposal_policy=policy or "propose"),
                           bind=lambda q: axis(q.field.role), strategy=strategy,
                           max_new_axes=2, max_trials=8, simplify=True)


def evaluate(session, case, arm):
    strategy, policy = ARMS[arm]
    task = Task(SUBJECT, ("books", "pages"), revision=case, confirm=("books",))
    extract = TextReader(task, CASES[case], session, parsers={k: positive for k in QUESTIONS})
    readings = {}

    def reader(task, item):
        obs = session.checked(extract, task, item)
        readings[item.key] = [obs.status, obs.value, obs.source, obs.quote]
        return obs

    def propose(task, ready, values):
        return session.checked(ModelProposer(session), task, ready, values)

    start = len(session.requests)
    out = _evolve(task, reader, strategy, policy, propose)
    result = out.result
    requests = session.requests[start:]
    proposals = [session.cache[key]["proposals"] for key in dict.fromkeys(requests)
                 if json.loads(key)["operation"] == "propose"]
    proposed = [p["rule"] for batch in proposals for p in batch]
    return {
        "strategy": strategy, "stop": out.stop,
        "answers": {k: result.answers.get(k) if result else None for k in task.goals},
        "retained": [k for k in out.app.axes if k != "receipt"],
        "calls": len(requests), "unique": len(set(requests)), "readings": readings,
        "proposed": list(dict.fromkeys(proposed)), "empty": proposals.count([]),
        "trials": len(out.history)-1, "checks": out.checks,
        "comparison": out.comparison.status if out.comparison else None,
        "path": out.comparison.selected_path if out.comparison else None,
        "follow_up": out.follow_up.to_dict() if out.follow_up else None,
        "replay": out.reduction.status if out.reduction else None,
        "history": [(t.added, t.gained, t.decision) for t in out.history[1:]],
    }


def _replay_reading(task, item, reading, original, revised):
    """Check complete source equality and the literal quote on a new revision."""
    status, value, source, quote = reading
    if (status != "known" or source not in original or source not in revised
            or original[source] != revised[source]):
        raise ValueError("材料已变更或先前未读到该字段")
    reply = dict(axis=item.key, status=status, source=source, quote=quote, value=str(value))
    return TextReader(task, {source: revised[source]}, lambda _: reply,
                      parsers={item.key: positive})(task, item)


def supplement(session):
    """Revisit R17 on a new revision. Only the template document has changed."""
    archive = Session(None, readings=recorded_observations(), max_calls=0)
    before = evaluate(archive, "missing", "read_only")
    questions = before["follow_up"]["questions"] if before["follow_up"] else ()
    if len(questions) != 1:
        raise ValueError("本次实验仅支持一项追问")
    question, = questions
    if question["key"] != "rows" or question["status"] != "unknown":
        raise ValueError("预期追问缺失的模板行数")
    task = Task(SUBJECT, ("books", "pages"), revision="supplement", confirm=("books",))
    revised = {**CASES["missing"], "form": NEW_FORM}
    fresh = TextReader(task, {"form": NEW_FORM}, session, parsers={"rows": positive})
    received = {}

    def reader(task, item):
        if item.key == question["key"]:
            if item.question != question["question"]:
                raise ValueError("本轮观察问题与追问不一致")
            obs = fresh(task, item)
            received[item.key] = [obs.status, obs.value, obs.source, obs.quote]
            return obs
        # The other three sources are fixed and independent in this fixture.
        # Require full document equality as well as rechecking the original quote.
        return _replay_reading(task, item, before["readings"][item.key], CASES["missing"], revised)

    out = _evolve(task, reader)
    return {"before": before["answers"], "stop_before": before["stop"],
            "follow_up": before["follow_up"], "received": received,
            "after": dict(out.result.answers) if out.result else None, "stop_after": out.stop,
            "retained": [k for k in out.app.axes if k != "receipt"],
            "replay": out.reduction.status if out.reduction else None}


def switch_questions(live=None):
    """Ask A, B, A on one fixed source revision. Optionally ask C about a new field."""
    first = Task(SUBJECT, ("books", "pages"), revision="complete", confirm=("books",))
    second = Task(SUBJECT, ("scanned",), revision="complete")
    archive = Session(None, readings=recorded_observations(), max_calls=0)
    original = TextReader(first, DOCUMENTS, archive, parsers={k: positive for k in QUESTIONS})
    received = {}

    def read(task, item):
        if item.key != "planned":
            return original(task, item)
        if live is None:
            raise ValueError("回放阶段不请求新的计划数")
        desk = TextReader(first, {"desk": DOCUMENTS["desk"]}, live, parsers={"planned": positive})
        obs = desk(task, item)
        received[item.key] = [obs.status, obs.value, obs.source, obs.quote]
        return obs

    inquiry = domain(switching=True).session(reader=read, bind=lambda q: axis(q.field.role))
    schedule = [(first, 4), (second, 0), (first, 0)]
    if live is not None:
        schedule.append((Task(SUBJECT, ("shortfall",), revision="complete"), 1))
    turns = []
    for task, budget in schedule:
        out = inquiry.ask(task, max_new_axes=2, limits=Limits(read_budget=budget))
        turns.append({"goals": task.goals, "stop": out.stop, "spent": out.spent,
                      "answers": dict(out.result.answers) if out.result else None,
                      "checks": out.checks, "optimal": out.comparison.optimal,
                      "focus": out.focus.to_dict() if out.focus else None})
        if out.focus is None:
            break
    return {"turns": turns, "received": received}


def distill_questions(live=None):
    """Compare local and joint retention, then challenge the omitted source."""
    first = Task(SUBJECT, ("books", "pages"), revision="complete", confirm=("books",))
    second = Task(SUBJECT, ("scanned",), revision="complete")
    desk = Task(SUBJECT, ("receipt",), revision="complete")
    records = recorded_observations()
    archive = Session(None, readings=records, max_calls=0)
    reader = TextReader(first, DOCUMENTS, archive, parsers={k: positive for k in QUESTIONS})
    app = domain(switching=True)

    def bind(q):
        return axis(q.field.role)

    inquiry = app.session(reader=reader, bind=bind)
    local = []
    for question in (first, second):
        out = inquiry.ask(question, max_new_axes=2)
        if out.focus is None:
            raise ValueError("原问题未取得完整证明")
        local.append(out.focus.active)
    snapshot = inquiry.distill()
    extended = inquiry.distill(first, second, desk)
    if snapshot.status != "ready" or extended.status != "ready":
        raise ValueError("保留方案未通过核查")
    report = {
        "individual": local, "joint": snapshot.to_dict(),
        "answers": [dict(snapshot.replay(t).answers) for t in (first, second)],
        "without": [snapshot.without(k).to_dict() for k in snapshot.axes],
        "with_receipt": extended.to_dict(),
        "limit_three": inquiry.distill(first, second, desk, max_axes=3).status,
    }
    changed = Task(SUBJECT, first.goals, revision="desk-correction", confirm=first.confirm)
    try:
        snapshot.replay(changed)
    except ValueError:
        report["revision_blocked"] = True
    else:
        raise ValueError("旧记忆不应跨修订使用")

    # A new session, no old answer. The only edited document is the desk log.
    revised = {**DOCUMENTS, "desk": REVISED_DESK}
    correction = {"desk": REVISED_DESK}
    source = TextReader(changed, correction, live, parsers={"receipt": positive}) if live else None

    def read(task, item):
        if item.key == "receipt":
            obs = (source(task, item) if source else
                   _replay_reading(task, item, records[changed.revision][item.key], correction, revised))
            report["received"] = [obs.status, obs.value, obs.source, obs.quote]
            return obs
        return _replay_reading(task, item, records["complete"][item.key], DOCUMENTS, revised)

    fresh = app.session(reader=read, bind=bind)
    last = fresh.ask(changed, max_new_axes=2)
    report.update(revised_status=last.stop, cleared=fresh.distill().status,
                  revised_answers=None if last.result is None else dict(last.result.answers))
    return report


def _split_domain(split_rules=False, *, pure=False):
    """Both the itemized count and the optional total belong to the same seal log."""
    base = domain().domain
    details = (Axis("east", "东区签收整箱数"), Axis("west", "西区签收整箱数"))
    fields = {k: Field(UNITS.get(k, "箱"), k, SUBJECT) for k in ("receipt", "east", "west", "rows")}
    basis = Principle("seal", "整数加法", "两区互斥且穷尽本批次签收箱",
                      "同一批次同一份封签记录", "各区箱数之和等于总箱数",
                      "合计与分项不一致", "本实验仓库封签记录")
    split = Operator("sum", (("east", "箱"), ("west", "箱")), ("boxes", "箱"),
                     "两区合计几箱？", basis, sum, lambda v, y: y-v[0] == v[1])
    total = Operator("stated", (("total", "箱"),), ("boxes", "箱"),
                     "仓库直接记录了几箱？", basis, lambda v: v[0], lambda v, y: v[0] == y)
    # The review log is outside this fixture. Confirmation requires desk and warehouse.
    methods = tuple(op for op in base.operators if op.key != "count")
    axes = (axis("receipt"), *details, axis("rows"))
    if split_rules:
        if pure:
            split = replace(split, pure=True)
            methods = tuple(replace(op, pure=True) for op in methods)
        # Same arithmetic, but adopting the printed count for one goal no
        # longer automatically enables it for the other.
        reserve = tuple(replace(op, key="stated_"+op.key, inputs=total.inputs + op.inputs[1:])
                        for op in methods if op.key in ("pack", "detail"))
        return Lantern.from_types(axes, fields, (split, *methods), base.targets,
                                  reserve=reserve, version="R17-pure" if pure else "R17-separate")
    return Lantern.from_types(axes, fields, (split, total, *methods), base.targets, version="R17-split")


def minimal_questions(live=None, *, split_rules=False):
    """A correct answer is available before reading the explicitly stated total."""
    app = _split_domain(split_rules)
    task = Task(SUBJECT, ("books", "pages"), revision="split", confirm=("books",))
    docs = {"seal": SPLIT_SEAL, "desk": DOCUMENTS["desk"], "form": DOCUMENTS["form"]}
    records = recorded_observations()
    parts = {"east": ["known", 6, "seal", "东区签收 6 箱"],
             "west": ["known", 5, "seal", "西区签收 5 箱"]}
    received = {}

    def bind(q):
        if q.field.role != "total":
            raise ValueError("只允许补读仓库合计")
        return Axis("total", "R17 最终签收合计几箱？仅摘录合计项的阿拉伯数字，"
                    "不含单位，不自行加总。引文逐字复制含 R17 的完整一句，"
                    "不要省略两个分区。原文未写合计则返回 unknown。")

    def read(t, item):
        if item.key in parts:
            return _replay_reading(t, item, parts[item.key], docs, docs)
        if item.key != "total":
            return _replay_reading(t, item, records["complete"][item.key], DOCUMENTS, docs)
        if live is not None:
            try:
                obs = TextReader(t, {"seal": SPLIT_SEAL}, live, parsers={"total": positive})(t, item)
            except (TypeError, ValueError) as exc:
                if live.progress:
                    print("封签合计未通过格式或引文核查", str(exc)[:80], flush=True)
                raise
        else:
            obs = _replay_reading(t, item, records["split"]["total"], docs, docs)
        received[item.key] = [obs.status, obs.value, obs.source, obs.quote]
        return obs

    results = {}
    runs = (("adaptive", app, "adaptive", 1), ("minimal", app, "minimal", 1))
    if split_rules:
        pure = _split_domain(True, pure=True)
        runs = (("one_trial", app, "minimal", 1), ("all_trials", app, "minimal", 3),
                ("reuse_one", pure, "minimal", 1), ("reuse_all", pure, "minimal", 3))
    for label, domain_app, mode, trials in runs:
        out = domain_app.evolve(task, reader=read, bind=bind, strategy=mode, max_trials=trials,
                                max_new_axes=1, simplify=True, limits=Limits(read_budget=5))
        plan = out.reduction.plan if out.reduction else None
        results[label] = {
            "stop": out.stop, "spent": out.spent, "checks": out.checks,
            "attempts": out.comparison.attempted, "optimal": out.comparison.optimal,
            "answers": dict(out.result.answers) if out.result else None,
            "retained": plan.axes if plan else None, "confirmed": plan.confirmed if plan else None,
        }
        if split_rules:
            results[label]["search"] = out.comparison.status
            results[label]["reused_checks"] = out.reused_checks
            results[label]["replay_checks"] = out.reduction.checks if out.reduction else 0
            results[label]["restore_checks"] = out.restore_checks
            results[label]["total_checks"] = out.total_checks
            results[label]["first"] = [key for trial in out.history[1:2]
                                       for h in trial.hypotheses for key in h.activate]
    return {"results": results, "received": received}


def compare(session, mode):
    # Finish the extraction controls on all revisions before asking for rankings.
    failed = False
    for arms in MODES[mode]:
        for case, documents in CASES.items():
            before = session.calls.copy()
            for arm in arms:
                try:
                    row = (session.checked(direct, session, documents) if arm == "direct"
                           else evaluate(session, case, arm))
                    print(case, arm, json.dumps(row, ensure_ascii=False), flush=True)
                except (AgnesOutputError, ValueError, TypeError) as exc:
                    op = json.loads(session.requests[-1])["operation"]
                    print(case, arm, op, "未通过输出核查", type(exc).__name__, str(exc)[:80], flush=True)
                    failed = True
            print(case, dict(session.calls - before), flush=True)
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=(*MODES, "supplement", "wake", "wake-live",
                                           "distill", "distill-live", "minimal", "minimal-live"),
                        default="replay",
                        help="replay 只回放，supplement 只追问新模板，evidence 实调读数，"
                             "rank 用留存读数实调排序，full 全部实调，wake 离线换问题，"
                             "wake-live 追加一次计划数提取，distill 离线联合精简，"
                             "distill-live 再实调一次修订后的签收簿，minimal 离线比较替换方案，"
                             "minimal-live 只实调封签合计")
    parser.add_argument("--split-rules", action="store_true",
                        help="在 minimal 或 minimal-live 中分开登记两条替代规则，对比试用次数和纯运算复用")
    args = parser.parse_args()
    mode = args.mode
    if args.split_rules and mode not in ("minimal", "minimal-live"):
        parser.error("--split-rules 仅适用于 minimal 和 minimal-live")
    start = monotonic()
    session = None
    try:
        client = None if mode in ("replay", "wake", "distill", "minimal") else AgnesClient()
        readings = recorded_observations() if mode in ("replay", "rank") else None
        limit = {"replay": 0, "supplement": 1, "evidence": 18, "rank": 14,
                 "full": MAX_CALLS, "wake": 0, "wake-live": 1, "distill": 0, "distill-live": 1,
                 "minimal": 0, "minimal-live": 1}[mode]
        session = Session(client, progress=True, readings=readings, max_calls=limit)
        print(datetime.now().astimezone().isoformat(timespec="seconds"), mode,
              client.model if client else "offline", flush=True)
        if mode == "supplement":
            print(json.dumps(supplement(session), ensure_ascii=False))
            return 0
        if mode in ("wake", "wake-live"):
            rows = switch_questions(session if mode == "wake-live" else None)
            print(json.dumps(rows, ensure_ascii=False))
            return int(any(turn["focus"] is None for turn in rows["turns"]))
        if mode in ("distill", "distill-live"):
            rows = distill_questions(session if mode == "distill-live" else None)
            print(json.dumps(rows, ensure_ascii=False))
            return int(rows["revised_status"] != "conflict" or rows["cleared"] != "empty")
        if mode in ("minimal", "minimal-live"):
            rows = minimal_questions(session if mode == "minimal-live" else None,
                                     split_rules=args.split_rules)
            print(json.dumps(rows, ensure_ascii=False))
            return int(any(r["stop"] != "resolved" for r in rows["results"].values()))
        return compare(session, mode)
    except AgnesError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (ValueError, TypeError):
        print("追问或回放数据未通过核查。", file=sys.stderr)
        return 1
    finally:
        if session is not None:
            total = sum(session.tokens) if None not in session.tokens else None
            print("HTTP", dict(session.calls), "retries", len(session.retried),
                  "service_errors", session.service_errors, "total_tokens", total,
                  "seconds", round(monotonic()-start, 2))


if __name__ == "__main__":
    raise SystemExit(main())
