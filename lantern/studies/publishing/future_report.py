"""Render only the round-eight Markdown report."""
from lantern.discrete.future import ThresholdSpace
from lantern.theory import MORPHOMETRY
from lantern.studies.publishing.transfer_report import NAMES


def _threshold_table(t):
    rows = ["| 编号上限 | 实际编号数 | 每条比特 | 同一新右重最多回查 | 一个最坏右重 | 各自选右重最多回查 |",
            "|---:|---:|---:|---:|---:|---:|"]
    for k, burden in t["risks"].items():
        states = t["states"][k]
        rows.append(f"| {k} | {states} | {(states-1).bit_length()} | {burden.worst} "
                    f"| {burden.witness} | {burden.separate} |")
    return "\n".join(rows)


def _ratio_table(p):
    years = tuple(p["risks"])
    headers = " | ".join(f"{y} 年 {p['risks'][y][11].total} 条" for y in years)
    rows = [f"| 分组方式 | 编号上限 | 实际编号数 | {headers} |", "|---|---:|---:|---:|---:|---:|"]
    for mode, counts, risk in (("单独优化", "states", "risks"), ("只拆旧组", "safe_states", "protected")):
        for k, used in p[counts].items():
            measured = " | ".join(str(p[risk][y][k].worst) for y in years)
            rows.append(f"| {mode} | {k} | {used} | {measured} |")
    return "\n".join(rows)


def _path(log):
    return " → ".join(f"{k} {NAMES[v]}（余 {left} 种）" for k, v, left in log)


def _costs(curve, total):
    rows = ["| 备选题数 | 最少总提问数 | 平均每种 | 相对上一行少问 |",
            "|---:|---:|---:|---:|"]
    previous = None
    for pool, paid in curve.options:
        saving = previous-paid if previous is not None else "—"
        rows.append(f"| {len(pool)} | {paid} | {paid/total:.3f} | {saving} |")
        previous = paid
    return "\n".join(rows)


def render(report):
    t, p, r = (report[k] for k in ("thresholds", "ratios", "routes"))
    base, compact = t["risks"][11], t["risks"][16]
    risk, oracle = p["risks"], p["retrospective"]
    changed = risk[2008][24]
    fixed, small, fast = r["fixed"], r["small"], r["best"]
    curve = r["curve"]
    original, expanded = curve.options[0][0], curve.options[1][0]
    removed = "、".join(k for k in original if k not in expanded)
    added = "、".join(k for k in expanded if k not in original)
    n = r["families"]["原右左"]
    small_n, fast_n = len(small["pools"][0]), len(fast["pools"][0])
    hist = "，".join(f"{v} 种问 {k} 次" for k, v in fast["lengths"].items())
    families = "，".join(f"{k} {v} 类" for k, v in r["families"].items())
    tiny = ThresholdSpace([1, 2, 2, 2, 2, 2, 3], finite=True)
    linear = tiny.fit(2, contiguous=True).burden(tiny.values).worst
    free = tiny.fit(2).burden(tiny.values).worst
    return f"""# 灯笼实验 08 · 未来的问题还不知道，该保留什么？

[上轮实验](TRANSFER.md)先知道六个问题，再精简答案。这一轮先锁定摘要，之后才让人指定比较的数值。接着再换一种问法，检查先前省略的区别是否重新变得必要。

**这轮最值得区分的三个数，是记住多少、准备多少题、每次实际问多少题。** 同样是天平，若只换右重，每种摆放用 4 比特，就能保证一次统一提问最多回查 {compact.worst} 种摆放。若改挂点也在允许范围内，所有问题合起来足以还原 {n} 种原始摆放。此时若要逐一认出摆放，固定问法至少问 {fixed.questions} 题，边答边问最多 {fast['depth']} 题。

## 一、先把问题里的一个数留空

固定天平的左重、左距和右距，沿用上一轮通过检验的临界重量 **x = 左重 × 左距 ÷ 右距**。未来的右重 t 暂时未知。x 大于 t 时左倾，两者相等时平衡，x 小于 t 时右倾。原先右重为 1、2、3、4、5 的五问都要保留。

一条摘要只存一个编号。某个编号若代表 1.2 到 1.4 之间的几个临界值，问右重 2 时，整组都右倾。问右重 1.3 时，如果组内既有更小的值又有更大的值，摘要就不够了。这时回查原始记录。原始记录拿不到就保留未知。

**怎样分组，才能在别人挑选最难的 t 时也尽量少查？** 先按前五问的答案划组，再在每组内按 x 排序。某个数值如果出现很多次，可以单独给它一个编号。余下的值按顺序分段。算法同时选择哪些值单列、在哪些位置分段。

{_threshold_table(t)}

每列回查数的分母都是 {n} 种摆放。一次回查按一条原始记录计，记录内读几个字段另算。编号的比特数按定长编码计算，共用表、规则和原始材料另计。

- 保留五问只需 {t['states'][11]} 个编号。用足 4 比特提供的 16 个编号，同一个新右重最多需要回查的摆放数从 {base.worst} 降到 **{compact.worst}**。若再降到 {compact.worst-1}，至少要 {t['next']} 个编号。要对任意右重都无需回查，则需要 {t['exact']} 个。
- 只看原刻度之间的 1.5、2.5、3.5、4.5，旧分组分别回查 {'、'.join(map(str, t['halves'][11]))} 种，16 个编号分别回查 {'、'.join(map(str, t['halves'][16]))} 种。改善集中在部分问题上。
- **如果每条记录都能被单独挑一个最难的问题**，这套 16 类方案可能要回查 {compact.separate} 条。因为每个包含不同数值的组都能找到让它产生分歧的 t。前面 {compact.worst} 条的上限要求整批共用同一个 t。

### 为什么可以跳过中间一个数？

拿七条记录做小试验，数值是 1、2、2、2、2、2、3，只给两个编号。强制把数轴切成连续两段，最坏要查 {linear} 条。让五个 2 单独共用一个编号，把 1 和 3 放在另一组，最坏只查 {free} 条。哪怕恰好问到 2，五个 2 都能直接答。**相距很远的值有时可以合并，关键是这种合并会影响多少次判断。**

### 为什么这个上限已经最小？

这里允许同值共用一个编号，必须对登记问题精确作答。每次用同一阈值对全体进行小于、等于、大于的比较。设最多允许 B 条记录需要回查。

1. 保留旧问题意味着旧答案不同的值不能合并。单独编码的精确值可以先抽走。看一个旧组中剩下的非精确编号，每个编号里的训练值从最小到最大形成一个范围。
2. 取这些范围里最小的右端点 u。所有还包含不大于 u 的记录的范围都覆盖 u。把阈值设为 u，它们都无法确定答案，合计最多 B 条。即使范围只有一个训练值，只要该编号还允许别的输入，问这个训练值时也会产生分歧。
3. 把不大于 u 的剩余记录合成一段，至少能用掉一个原编号覆盖的全部剩余记录。重复这一步，每段最多 B 条，所需段数不会超过原来。没有训练记录但仍允许新值的空隙也要覆盖。这样就能在单列精确值后，只搜索按序分段的方案。
4. 单列哪些值还不知道。程序用动态规划分别尝试单列当前值或放入普通段。单列选择一旦固定，每段从左到右尽量放满即可。对相同的段剩余容量，只保留已用编号最少的方案。最后二分搜索可行的最小 B，若并列就少用编号。

程序用精确分数计算，并核对所有端点、实际读数、相邻端点间的代表值和两端外侧。比较结果或可否确定只会在这些分界处改变。小规模测试还穷举了所有分组，允许交错、不连续的组参与竞争。

## 二、换成实测值，扩容会不会反而退步？

采用 [Palmer Penguins 实测记录](https://allisonhorst.github.io/palmerpenguins/reference/penguins.html)，只读取年份、喙长和喙深。按[形态测量中的比例关系]({MORPHOMETRY})登记同一部位、同单位的长度比。这里检验对喙长 ÷ 喙深这个数值的追问能力，未使用物种标签。2、2.25、2.5、2.75、3 是为实验选定的五个旧阈值，没有生物分类含义。

只用 2007 年确定分组。2008、2009 年直接套用已经固定的编码。按原文件中的十进制数精确计算，三年分别跳过 {'、'.join(map(str, p['missing'].values()))} 条缺测记录。未见过的正比值也有对应区间，训练时碰巧只出现一个值的区间仍可能容纳别的值。

下表记录每年用一个最难的统一阈值时，最多回查多少条。不同年份的最难阈值可以不同。前五行都从头计算，最后两行要求每个新编号可以还原容量为 20 时的旧编号。

{_ratio_table(p)}

**一个反例。** 容量从 20 放宽到 24，训练年的最坏回查量从 {risk[2007][20].worst} 降到 {risk[2007][24].worst}，2008 年却从 {risk[2008][20].worst} 升到 {changed.worst}。即便固定为同一个阈值 {changed.witness}，这一年也从 {p['old_at_witness']} 条升到 {changed.worst} 条。重新分组时边界移动了，更多新记录落在同一个会产生分歧的区间里。若事后直接按各年数据求 16 个编号的最优值，2008、2009 年分别为 {oracle[2008]} 和 {oracle[2009]} 条。它们只能用作事后参照。

**怎样保证扩容之后仍然答得出旧题？** 给新编号加一道检查。只要同一个新编号总能还原同一个旧编号，新组就是旧组的子集。原先组内意见一致的任何问题，在子集内仍然一致。这个性质与下一年的样本分布无关。程序在全部正值区间上核对了这张对应表，包括两年都没见过的数值。

代价也能数出来。旧分组中有 {p['max_groups']} 个组同时达到 {risk[2007][20].worst} 条的上限，要降到 {risk[2007][20].worst-1} 条，每组都要拆开。只细分旧组至少要 {p['next']} 个编号。24 个做不到，程序按并列时少用编号的规则停在原方案。容量放宽到 32 时，只拆旧组用 {p['safe_states'][32]} 个编号就能做到表中最后一行。

只拆旧组的对照是看到跨年退步后追加的。后两年再次用于诊断，不能算新的独立验证。扩容保证也有方向性。**新编号能还原旧编号，只有旧编号时仍可能需要原始记录才能升级。**

## 三、连问题的方向也换掉

回到天平。现在只能向一个知道原始摆放的回答者提问，每次只得到左倾、平衡或右倾。每题都从原始摆放重新开始。我们要通过这些回答，找出原来的左重、左距和右距。

| 题型 | 可以怎样问 | 例子 |
|---|---|---|
| 原 | 只指定右重 | 原2 表示右重设为 2 |
| 右 | 指定右重和右距 | 右24 表示右重设为 2，右距改为 4 |
| 左 | 指定右重和左距 | 左23 表示右重设为 2，左距改为 3 |

每个指定值都取 1 到 5 的整数。{r['settings']} 道题去掉整列回答完全相同的重复题，余 {r['distinct']} 种。不同题型能把 {n} 种原始摆放区分到什么程度？

{families}。相邻的字表示合用这几类问题。**三类问题合起来可以还原每种摆放。** 任何两个不同摆放只要共用一个编号，总能从这些合法问题中找到至少一道反例。想离开原始材料仍能直接答全，至少需要 {n} 个编号，也就是 {(n-1).bit_length()} 比特。

### 固定问完，还是根据答案继续问？

| 策略 | 全局准备的题数 | 单次最多问 | 识别全部 {n} 种的总提问数 | 平均每种 |
|---|---:|---:|---:|---:|
| 预先定题，每次全部问完 | {fixed.questions} | {fixed.questions} | {fixed.questions*n} | {fixed.questions} |
| 先把题库减到最小，再按答案选题 | {small_n} | {small['depth']} | {small['total']} | {small['total']/n:.3f} |
| 先保证最坏步数最少，再减少总提问，最后精简题库 | {fast_n} | {fast['depth']} | {fast['total']} | {fast['total']/n:.3f} |

从 {small_n} 道备选题扩大到 {fast_n} 道，总共少问 {small['total']-fast['total']} 次，最坏步数相同。若只看最坏步数，{small_n} 道已经够用。若还追求表里最低的平均提问数，需要至少 {fast_n} 道。

看同一摆放（左重 2，左距 3，右距 3）走出的两条路。括号内是仍符合全部已知答案的摆放数。

- 备 {small_n} 题时，{_path(small['examples'][2,3,3])}。
- 备 {fast_n} 题时，{_path(fast['examples'][2,3,3])}。

两条路都回到了这一种摆放。后一棵树中，{hist}。若回答缺失、与之前的答案矛盾或提问预算用尽，程序会停止，保留未确定的状态。

### 多备一道题值多少？

保持每种摆放最多问 {curve.depth} 次，逐档限制可用题目总数。每一档都可以重新选题，也可以改变提问顺序。

{_costs(curve, n)}

**题库多一个位置，有时值得重选五道题。** 从所有达到 {small['total']} 次的 17 题方案中任选一套，保留全部旧题并追加一题，即使重排整棵树，最好也需要 {curve.append_one} 次。允许重选 18 道题，最少只需 {curve.options[1][1]} 次。一种达到该结果的换法是从下文列出的 17 题方案中去掉{removed}，加入{added}。

这里没有唯一的性价比最优点。举例说，若识别全部 {n} 种摆放各一次，每多维护一道题相当于多问 5 次，就把总提问数加上题库大小的 5 倍。此时 18 题总成本最低。这个换算是举例，实际使用时应按任务频率和维护成本重算。

### 最少题数怎样核实？

- 固定问法要把 {n*(n-1)//2} 对摆放逐一分开。为每一对列出能区分它们的题，去掉重复和被更严格要求涵盖的集合，剩下 {fixed.constraints} 条约束。每次取一条未满足的约束，逐个尝试其中的题，递归求剩下的最少题数。共有 {len(fixed.solutions)} 套不同的最小题集，每套都验证了 {n} 种摆放。
- 自适应问法按允许的最坏步数从小到大搜索。某题把当前候选按回答分成几组，**每一组**都能在剩余步数内分清，这道题才可行。{fast['depth']-1} 步无解，{fast['depth']} 步有解。随后最小化每个分支实际提问数的总和，合并各分支用到的题目时按并集计数，保留可能与其他分支共用题目的方案。最终有 {len(fast['pools'])} 套最小题库达到最后一行的前两个目标。
- 逐档搜索时，先求允许用全部剩余题目时开销最小的树。若更小的题库还能改进当前记录，必然要舍弃这棵树的至少一道题。按第一道舍弃的题分支，再用尚未分开的摆放对计算题库规模下限。每一档选出的题库都重新建树，并用原标签回放。另用独立的递归搜索逐套核对了全部 10 套可区分的 17 题组合及 784 套可区分的 18 题组合。
- 例如最小的 {small_n} 题方案可用 {'、'.join(small['pools'][0])}。达到最低平均提问数的一套题是 {'、'.join(fast['pools'][0])}。

## 边界与复现

这里的汇聚有明确条件。问题范围、回答规则和候选摆放都固定，并且问题足以分开候选。此时可以有多条路径走到同一结论。允许的问题变少，终点可能只剩一组无法再区分的摆放。单次提问数、不同题目的总数、摘要所需比特数和原始字段读取数分别计量。

天平沿用 R. Siegler 的 [UCI Balance Scale](https://doi.org/10.24432/C5488X)，依规则生成，按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 使用。先用[第七轮](TRANSFER.md)通过检验的力矩关系规划，再与原表逐题核对，模拟回答者每次只返回一个标签。{r['settings']*n} 次配对复用 625 条记录。非整数或原刻度之外的右重只作[理想天平模型](https://openstax.org/books/university-physics-volume-1/pages/12-1-conditions-for-static-equilibrium)的数学推演。企鹅数据由 Palmer Station LTER 和 K. Gorman 提供，经 Horst、Hill 和 Gorman 整理，采用 CC0。[数据来源与许可](../../../lantern/data/SOURCES.md)

这些数据在前几轮用过。实验没有计入维护题库、查表以及实际移动装置的成本。三种回答都假定准确。大题库下精确搜索可能很慢，识别结果只适用于声明的候选范围。

在项目根目录执行 `python -m lantern.studies.future_study` 重建本文，执行 `python -m unittest discover` 运行测试。以下示例只用编号回答，证据不足时返回 `None`。

~~~python
from lantern import ThresholdSpace

space = ThresholdSpace([1, 2, 2, 2, 2, 2, 3], finite=True)
book = space.fit(2)
assert book.encode(1) == book.encode(3)
assert book.compare(book.encode(2), 2) == 0
assert book.compare(book.encode(1), 2) is None
assert book.compare(book.encode(1), 2, lambda: 1) == -1
~~~

[阈值分组](../../../lantern/discrete/future.py) · [选题搜索](../../../lantern/discrete/separation.py) · [实验代码](../../../lantern/studies/future_study.py) · [穷举对照与测试](../../../lantern/tests/discrete/test_future.py) · [返回目录](../../../lantern/README.md)
"""
