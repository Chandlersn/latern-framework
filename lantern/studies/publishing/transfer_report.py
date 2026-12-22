"""Write a single Markdown report from the measured counts and read traces."""


NAMES = {"L": "左倾", "B": "平衡", "R": "右倾"}


def _reads(summary):
    return sum(q["reads"] for q in summary["by_goal"].values())


def _table(summaries, titles, size):
    rows = ["| 保留内容 | 状态数 | 每份比特 | 初次读取 | 直接答出 | 追问时补读 |",
            "|---|---:|---:|---:|---:|---:|"]
    for k, title in titles:
        m = summaries[k]
        total = size * len(m["by_goal"])
        rows.append(f"| {title} | {m['states']} | {m['bits']} | {m['initial_reads']} "
                    f"| {m['coverage']}/{total} | {_reads(m)} |")
    return "\n".join(rows)


def _examples(replay):
    rows = ["| 摆放 | 左重 | 左距 | 原右距 | 五个答案 | 补读 | 第六问 |",
            "|---|---:|---:|---:|---|---|---|"]
    for name, key in zip("甲乙丙", ("211", "233", "244")):
        entry = replay[key]["five"]
        answers = "、".join(NAMES[label] for label in entry["stored"])
        query = entry["queries"]["move"]
        trace = "、".join(f"{k} {v}" for k, v in query["trace"])
        rows.append(f"| {name} | {key[0]} | {key[1]} | {key[2]} | {answers} "
                    f"| {trace} | {NAMES[query['answer']]} |")
    return "\n".join(rows)


def render(report, replay):
    m, extension = report["summaries"], report["extension"]
    updated, changes = extension["summaries"], extension["upgrades_by_reads"]
    scores, collisions = report["scores"], report["collisions"]
    rejected, fitted = report["trials"]
    held = [scores[k] for k in ("new_left", "new_right")]
    n = len(replay)
    first = (("one", "只记右重为 3 的答案"), ("odd", "记右重为 1、3、5 的答案"),
             ("five", "记五档答案"), ("menu", "4 比特内选问题"), ("packed", "4 比特内合并答案组合"),
             ("six", "记全部六问"), ("exact", "记精确临界重量"))
    second = (("six", "沿用六问摘要"), ("adjusted", "按七问重新分组"), ("seven", "记全部七问"))
    extra = sum(k*v for k, v in changes.items())
    before, after = (updated[k]["by_goal"]["left"] for k in ("six", "adjusted"))
    later = extension["after_answer"]
    precise = n - m["exact"]["by_goal"]["move"]["direct"]
    hist = [len(q["trace"]) for row in replay.values() for q in row["packed"]["queries"].values()]
    old, new = before["reads"], after["reads"]
    return f"""# 灯笼实验 07 · 精简以后，换个问题还能展开吗？

**一个摘要能省略哪些区别，取决于接下来要回答什么。** 这次把天平的 {n} 种摆放压成 {m['six']['states']} 类，六个问题都能直接回答。第七问换了移动的那一侧，原摘要只够直接回答 {before['direct']} 种。给每种摆放的记忆仍是 5 比特，重新分组后能答 {after['direct']} 种，原六问也全部保留。

## 先看一个反例

固定左重、左距和右距。前五问依次把右重设为 1 到 5。第六问把右重设为 3，右距改为 2。每道题都从原始摆放出发。

{_examples(replay)}

三种摆放在右重为 2 时都平衡，说明左侧力矩等于 **2 × 原右距**。新右侧力矩为 3 × 2，也就是 6。程序只需回查原右距，就能还原三个左侧力矩 2、6、8，分别得到三种答案。

这也解释了为何要追问一个刚被改掉的量。原右距和旧答案放在一起，恰好能推出没有直接保存的左侧力矩。只留下五个答案且再也无法查证，三种结论都说得通。

## 沿八步走一轮

1. **观察**　从训练集取出 {collisions['setups']} 种摆放，先看右重为 3 时的结果。
2. **投影**　对同一摆放再看右重为 1 和 5 时的结果，保留三次观察之间的对应关系。
3. **交叉**　找到 {collisions['pairs']} 对摆放，原先结果相同，至少一次换重后结果不同。这里数的是摆放对，多个对可以包含同一摆放。
4. **生成新维度**　追问右侧挂多重恰好平衡。程序只从已登记的同类量比较和[转动平衡条件]({report['principle']['source']})推导候选。理想水平杠杆两侧刻度一致，力垂直作用，右距为正，没有额外力矩。
5. **验证**　从训练数据学习低于、等于、高于临界值各对应哪种结果。三种关系都须出现，训练和验证中有一次冲突就撤回精确判断资格。
6. **精简**　把对一组问题回答完全相同的摆放编成同一个编号。容量更小时，再比较不同合并方式会让多少追问失去唯一答案。
7. **再次投影**　拿旧编号面对新问题，检查每一种相容摆放。若结果不一，列出导致不同结论的实例，按需读取原始字段。可以把新答案合入摘要，再按容量精简。
8. **适时停止**　剩余可能性都给出相同答案就停止读取。原始记录不可用、读数冲突、越界或预算用尽时，保留旧摘要并说明无法判断。

## 检验新维度

| 临界重量候选 | 训练答对 | 验证答对 | 处理 |
|---|---:|---:|---|
| {rejected['expression']} | {rejected['training'][0]}/{rejected['training'][1]} | {rejected['validation'][0]}/{rejected['validation'][1]} | 撤回 |
| {fitted['expression']} | {fitted['training'][0]}/{fitted['training'][1]} | {fitted['validation'][0]}/{fitted['validation'][1]} | 保留 |

训练只用左右重量都在 1、3、5 中的记录。验证用左重为 2、右重为奇数的记录。先固定规则和六问的编码方式，再核对两部分留出记录。左重为 4 且右重为奇数时答对 {held[0]['correct']}/{held[0]['total']}，右重为 2 或 4 时答对 {held[1]['correct']}/{held[1]['total']}。

沿用 R. Siegler 的 [UCI Balance Scale]({report['source']})，按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 使用。本轮重新划分 625 条记录，保留原标签，按不同设问查找对应记录。[数据说明](../../../lantern/data/SOURCES.md)列出了字段和来源。数据按已知公式生成，前几轮已经使用过。本轮检验的是给定理论能否迁移到留出的取值，尚缺独立的实物测量验证。

## 到底保留多少才够？

{_table(m, first, n)}

每种摆放、每道问题等权。初次读取是为 {n} 种摆放各生成一次摘要所读取的字段总数。追问时每次从相同的初始摘要重新开始，统计需要再查的字段。{n*6} 次追问复用原数据，允许足够补读时各方案都能答对。两列读取量分别计算，不能把直接答出次数当成新增的独立样本数。

- **给定问题，找下限。** 六问有 {m['six']['states']} 种不同答案组合。两个组合只要有一题不同，合并后就无法保证那一题直接答对。保留这 {m['six']['states']} 类既必要也足够。用定长编号要 {m['six']['bits']} 比特。单独保存精确临界重量要 {m['exact']['bits']} 比特，遇到第六问仍有 {precise} 种摆放需要回查。
- **给定容量，找取舍。** 4 比特最多表示 16 类。从六问和临界重量中枚举子集，最优保留第 1、3、4、5、6 问，可直接答 {m['menu']['coverage']} 次。允许按整个答案组合重新分组，可答 {m['packed']['coverage']} 次。剩余 {report['packing']['loss']} 次中，{hist.count(1)} 次补读一个字段，{hist.count(2)} 次补读两个。
- **明确优化目标。** 每组合并造成的损失等于组内摆放数乘以答案有分歧的题数。先用逐步合并得到一个可行值，再搜索互不重叠的合并方案。按每少占一个编号的最小损失估算剩余代价，排除无法改进的分支。这个最优值限于按答案组合编码、只对一致答案作答的规则。最少补读次数和最少补读字段数是两个目标，本轮优化前者。

## 再追问一次，什么时候值得更新？

保存六问摘要之后才提出第七问。把左距改为 2、右重设为 3，保持原右距。下表从头计算每种摘要。最后两行在知道第七问以后设计，用来评估适应新任务的能力。

{_table(updated, second, n)}

**手上只有旧摘要时，重编需要证据。** 用旧编号生成新的 5 比特编号，{changes[0]} 种摆放无需回查，{changes[1]} 种要读一个字段，{changes[2]} 种要读两个，共读 {extra} 次。每个新编号都与直接读取完整摆放生成的编号核对过。

| 每种摆放都问第七问 | 继续使用旧摘要 | 预先更新全部摘要 | 答完第一轮顺手重编 |
|---|---:|---:|---:|
| 一轮总读取 | {old} | {extra} + {new} = {extra+new} | {later['first_reads']} |
| 两轮总读取 | {old*2} | {extra} + {2*new} = {extra+2*new} | {later['first_reads']} + {new} = {later['first_reads']+new} |

**一个可执行的停止条件**是比较预期节省的读取和更新开销。若每种摆放都只问一次，提前更新没有节省。等真的问到时，旧六问加上刚获得的答案已经足以算出新编号。重编额外读取 {later['recoding_reads']} 次。下一轮有 {later['recall']} 种可以直接回答。

**刚答完也可能再次忘记。** 在这套 32 类编码中，仍有 {later['recheck']} 种摆放再次遇到第七问时需要补读。例如左重、左距、右距分别为（1，3，1）和（3，1，1）时，左侧力矩同为 3，旧六问完全相同。改左距后左侧力矩分别为 2 和 6，右侧为 3。两种摆放仍共用一个新编号，程序要再查左重，才能分辨{NAMES[replay['131']['adjusted']['queries']['left']['answer']]}和{NAMES[replay['311']['adjusted']['queries']['left']['answer']]}。若七问都要求无需回查，就得保留 {updated['seven']['states']} 类，需 {updated['seven']['bits']} 比特。

这里按每查一个字段计费，每轮只保留指定的摘要，不另存回答。比特数仅计每种摆放的定长编号。共用表、版本、工作内存、原始材料和访问开销另计。若新旧编号混用，还需区分版本。原始材料必须保持不变，程序不能发现所有未读字段的变化。大规模输入会使枚举和合并搜索迅速变贵。

## 复现

在项目根目录运行 `python -m lantern.studies.transfer_study` 重新生成本文，运行 `python -m unittest discover` 检查全部实验。只使用 Python 标准库。以下示例可以复现乙的追问。

~~~python
from lantern.studies.transfer_study import WEIGHTS, fit, partitions

parts = partitions()
engine, *_ = fit(parts["train"], parts["validation"])
facts = {{"左重": 2, "左距": 3, "右距": 3}}
token = engine.acquire(WEIGHTS, facts.__getitem__).summary
assert engine.ask(token, "move").status == "needs_source"
result = engine.ask(token, "move", {{"右距": 3}}.__getitem__)
assert result.conclusion == "B" and result.trace == (("右距", 3),)
assert engine.ask(result.summary, "move").conclusion == "B"
~~~

[候选推导](../../../lantern/discrete/threshold.py) · [按需回查和精简](../../../lantern/discrete/reprojection.py) · [合并搜索](../../../lantern/discrete/packing.py) · [实验与划分](../../../lantern/studies/transfer_study.py) · [验证用例](../../../lantern/tests/discrete/test_transfer.py) · [返回目录](../../../lantern/README.md)
"""
