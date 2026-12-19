"""Run the same fictional transfer through Agnes directly and through Lantern."""

import argparse
from collections import Counter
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
}
UNITS = {"receipt": "册", "scan": "个", "boxes": "箱", "rows": "行/页",
         "books": "册", "pages": "页"}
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


def domain():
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
    return Lantern.from_types([axis("receipt")], {"receipt": field("receipt")}, ops,
                              {k: field(k) for k in ("books", "pages")}, version="R17-v1")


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
                if attempt or exc.status not in (500, 502, 503, 504):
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
    out = domain().evolve(task, reader=reader, proposer=propose if policy else None,
                          limits=Limits(proposal_policy=policy or "propose"),
                          bind=lambda q: axis(q.field.role), strategy=strategy,
                          max_new_axes=2, max_trials=8, simplify=True)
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
        "replay": out.reduction.status if out.reduction else None,
        "history": [(t.added, t.gained, t.decision) for t in out.history[1:]],
    }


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
    parser.add_argument("--mode", choices=MODES, default="replay",
                        help="replay 只回放，evidence 实调读数，rank 用留存读数实调排序，full 全部实调")
    mode = parser.parse_args().mode
    start = monotonic()
    session = None
    try:
        client = None if mode == "replay" else AgnesClient()
        readings = recorded_observations() if mode in ("replay", "rank") else None
        limit = {"replay": 0, "evidence": 18, "rank": 14, "full": MAX_CALLS}[mode]
        session = Session(client, progress=True, readings=readings, max_calls=limit)
        print(datetime.now().astimezone().isoformat(timespec="seconds"), mode,
              client.model if client else "offline", flush=True)
        return compare(session, mode)
    except AgnesError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        if session is not None:
            total = sum(session.tokens) if None not in session.tokens else None
            print("HTTP", dict(session.calls), "retries", len(session.retried),
                  "service_errors", session.service_errors, "total_tokens", total,
                  "seconds", round(monotonic()-start, 2))


if __name__ == "__main__":
    raise SystemExit(main())
