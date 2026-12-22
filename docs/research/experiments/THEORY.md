# 灯笼实验 03 · 独立的维度如何产生新的问题

[切换方向做实验](../../../work/lantern-intersection.html)　·　[交叉实验记录](../../../lantern/studies/results/intersection.json)　·　[学科依据](../../../lantern/theory.py)　·　[选问原理](../../../lantern/README.md)

## 投影可以交叉

**工作公设。对同一对象或过程取得的多个投影，可以按它们共同指向的样本来交叉考察。单看一个投影没有预测力，仍要保留它参与有理论依据的联合检验的机会。**

设材料为 x。第一个问题把所有回答为 u 的材料归入 Aᵤ，第二个问题把回答为 v 的材料归入 Bᵥ。交叉格 Aᵤ ∩ Bᵥ 收集同时满足这两个条件的材料。两个答案甚至可以用完全不同的单位表示。关键在于能把它们对齐到同一次观察。若只有两份各自的统计汇总，没有配对信息，不能凭空补出交叉格。

- 两个问题含义不同，并不保证答案统计独立。统计独立的条件是各格的联合概率等于对应两个边缘概率的乘积。
- 独立也允许交叉。两个答案只要各自都有正概率，在独立分布中就有正概率一起出现。有限样本仍可能漏掉某些格。
- 有了交叉格，就能进一步问哪些格在当前任务中应当视为等价。学科原理约束合并方式，数据检验合并后还保留了什么。由旧读数计算的关系提供一种新问法，原始信息量没有增加。

以模拟面票为例，到店日和截止日各自都是绝对日期。把同一张票的两个日期对齐，再依据“截止日当天仍有效”的约定，就能问“到店日是否不晚于截止日”。差异很大的两组日期可能对应同一个答案。若只有出票日与到店日，当前规则不会把出票日当作截止日。

## 一个只给对称性、不给乘法公式的实验

在同一物体的一维运动过程中观察一个恒力与作用点的位移。两个分量都非零。目标是判断该力是否做正功。功是标量，重选坐标正向不应改变这个判断。物理依据见 [OpenStax 的标量积](https://openstax.org/books/university-physics-volume-1/pages/2-4-products-of-vectors)和[恒力做功](https://openstax.org/books/university-physics-volume-1/pages/7-1-work)。

1. 人给出同一坐标轴的反向变换。对任意符号向量 s，程序比较 s 和 −s，用字典序较大的一项代表两者。只用两个方向时，四种交叉自然归为两组。此时没有读过任何标签。
2. 程序在训练样本上学习每组对应的结果。改变标签名称时，分组保持不变，输出跟着训练样本改变。
3. 若只有一次提问机会，原有问题无法同时取得两个答案。程序按预算内实际走到的路径检查混淆，再检验新分组。若允许两问，分别问两个方向就足够了。
4. 独立枚举训练、验证、测试三组数值，每组 16 个等权输入。标签按同向为正功的已知规则构造。测试的恒力取 ±5、±7 N，位移取 ±5、±6 m，组合不与训练或验证重复。这里检验程序是否按设计工作，无法用人工标签给物理定律提供新证据。

| 测试格 | 位移为正 | 位移为负 |
| --- | --- | --- |
| 力为正 | 4 条正功 | 4 条负功 |
| 力为负 | 4 条负功 | 4 条正功 |

每行每列各占一半，四格各占四分之一。只看一行或一列，正负功各半。**区分目标的关系在两条对角线上。**

再把“同向或反向”记作第三条轴。固定力向右时，仍然有一半同向、一半反向。固定位移方向也一样。在这组等权样本中，**三条轴两两独立，却不相互独立**。如果三者相互独立，八种三元组合应各出现 2 次。实测只有四种组合各出现 4 次，其余四种都不可能。例如力和位移都向右，却被判成反向。这个结果依赖于本实验的分布。删去一个交叉格，两两独立也会消失。

这解释了为何需要保留联合记录。知道力和位移就能算出第三条轴，不能把它再算成一份独立的佐证。程序使用联合表，重复用到的原始字段也只计一次。见[实验日志](../../../lantern/studies/results/intersection.json)的 `dependence`。

| 策略 | 测试答对 | 实际提问总数 | 读取原始值总数 |
| --- | ---: | ---: | ---: |
| 只准问一个原始方向 | 8/16 | 0 | 0 |
| 分别问两个方向 | 16/16 | 32 | 32 |
| 允许按已知乘法公式计算功，拟合阈值 | 16/16 | 16 | 32 |
| 只提供坐标反向的对称性，允许一问 | 16/16 | 16 | 32 |
| 同样允许对称性，每条最多读一项 | 8/16 | 0 | 0 |

单看任一方向时，按每组多数标签最多答对 8 条。规划器发现提问没有收益会直接停止，表中 0 次提问对应按训练分布强制猜测。两项读数合并成一次判断不代表读取成本降低。零分量没有正负方向，这个分组遇到零会返回未知，乘法公式仍可计算零功。

**反例。** 保留全部输入，为每个输入各配一次甲、一次乙。32 条测试记录，联合比例仍然完全相同。方向分组进入了验证，新增维度为 0，策略答对 16/32。即使坐标反向的分组有依据，也无法用它预测无关标记。

## 学科依据在哪里起作用

[theory.py](../../../lantern/theory.py) 用 `Schema` 登记任务、事实来源、字段及理论适用理由。每个 `Field` 有单位、语义角色和对象范围。`hypotheses(schema)` 在接触目标标签前返回候选表达式，带有学科原理、适用条件、预期、反例与出处。字段名、单位或训练相关性都不能单独授权一项组合。

| 已登记关系 | 本轮采用的条件 | 依据 |
| --- | --- | --- |
| 到店日 ≤ 截止日 | 同一张票，明确约定截止日当天有效 | [时间排序](https://www.w3.org/TR/owl-time/)和[本地情境](../../../lantern/studies/study.py) |
| 纵向尺寸 ÷ 横向尺寸 | 同一部位、同单位、两者均为正。等比缩放时比值不变，异速生长仍可能影响它 | [形态测量中的大小与形状](https://doi.org/10.1007/s00427-016-0539-2) |
| 4πA/P² | 同一闭合轮廓的面积与周长，长度口径一致 | [ImageJ 轮廓测量](https://imagej.net/ij/docs/menus/analyze.html)及 [UCI 小麦字段定义](https://archive.ics.uci.edu/dataset/236/seeds) |
| Fₓ Δx 或整体反号分组 | 同一物体、过程和坐标轴，恒力以 N 计，位移以 m 计。两种关系分开实验 | [OpenStax 一维恒力做功](https://openstax.org/books/university-physics-volume-1/pages/7-1-work) |

[discovery.py](../../../lantern/discovery.py) 在训练集上拟合阈值、计算被分开的冲突样本对，再到验证集判断是否接纳。默认要求正确率至少提高 2 个百分点。训练候选数量及配对搜索存在上限，仍可能漏掉有用的组合。分支复查和材料读取沿用同一份字段说明。低层 `Model` 允许手工固定对照，模拟面票中的门店条件仅用于负对照。

这些原理和字段角色由人整理。程序能检查登记、字段匹配和数值条件，无法自动鉴定文献的权威性，也无法判断一段非空的适用理由是否真实。扩充规则时应先说明能用哪些事实、允许什么变换、为何适合当前任务、出现什么观察时应撤回，再在新材料上检验。预测失利会削弱这项关系在任务中的价值，不足以推翻它借用的几何或物理原理。

## 重跑第二轮材料

沿用[旧分区与数据来源](EXPERIMENTS.md)，每条最多问三次、读取两项原始测量，比较两份日志中的 `scores.two`。每条都按多数类别强制判断。

| 材料 | [第二轮](../../../lantern/studies/results/reserve_results.json) | [第三轮](../../../lantern/studies/results/grounded_reserve.json) | 原始读取总数，旧 → 新 |
| --- | ---: | ---: | ---: |
| [企鹅](https://allisonhorst.github.io/palmerpenguins/reference/penguins.html) | 103/119 | 111/119 | 238 → 238 |
| [鸢尾花](https://archive.ics.uci.edu/dataset/53/iris) | 142/150 | 142/150 | 193 → 193 |
| [小麦](https://archive.ics.uci.edu/dataset/236/seeds) | 198/210 | 188/210 | 420 → 369 |

企鹅保留了喙长与喙深之比和喙深阈值。小麦旧版曾选用周长与腹沟长度的差或比值，本轮未登记这两者之间的机制。已登记的紧实度可由面积和周长重新算出，按两项原始值计费，但没有被两项预算的模型保留。若要检验被排除的关系，应补上跨结构的学科依据再验证。本轮没有对材料做全新盲测，不能据此推断通用 AI 效果。

## 运行与检查

项目根目录下运行，Python 3.10 及以上，仅需标准库。前两个实验命令分别更新交叉实验和[面票、企鹅逐轮记录](../../../lantern/studies/results/grounded_results.json)。第三个命令生成三个数据集的复查结果。

~~~powershell
& 'D:/Python312/python.exe' -B -m lantern.studies.intersection
& 'D:/Python312/python.exe' -B -m lantern.studies.study --json lantern/studies/results/grounded_results.json
& 'D:/Python312/python.exe' -B -m lantern.studies.reserve --json lantern/studies/results/grounded_reserve.json
& 'D:/Python312/python.exe' -B -m unittest discover -s lantern/tests -t .
~~~

查看还没接触训练数据时可以提出什么问题。

~~~python
from lantern import hypotheses
from lantern.studies.intersection import SYMMETRY_SCHEMA, direction_groups
from lantern.studies.study import METRIC_SCHEMA

for schema in (SYMMETRY_SCHEMA, METRIC_SCHEMA):
    for h in hypotheses(schema):
        if h.right:
            print(h.key, h.scope, h.rationale)
            print(h.principle.condition, h.principle.refutation, h.principle.source)
print(direction_groups())
~~~

如果只想检查依据，可以只运行上面的 Python 片段。它不训练模型，也不读取标签。
