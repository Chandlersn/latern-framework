# 灯笼认知框架

**给定一个问题，哪些原始观察足以让我们重新得到答案？** 灯笼把同一份材料放在灯芯，沿不同的维度提问。框架用已登记的学科原理连接各次观察，检查推导和来源，再尝试用更少的证据保住答案。换个问题，原先沉睡的维度可以再次被选中。

[框架与接口](lantern/README.md) · [设计与接入指南](lantern/FRAMEWORK.md) · [模型实调与离线回放](lantern/AGNES_EXPERIMENT.md) · [Agent 知识库架构](lantern/AGENT_KNOWLEDGE_ARCHITECTURE.md) · [Agent 投影桥](lantern/AGENT_PROJECTION_BRIDGE.md) · [通用 Agent 路线](lantern/GENERAL_AGENT_ROADMAP.md) · [DSH 自动插拔接入](lantern/DSH_INTEGRATION.md) · [系统自审与迭代计划](lantern/SYSTEM_AUDIT.md) · [下一步推理路线](lantern/ROADMAP.md)

## 运行架构

[![灯笼架构图。单次推理从目标反推到证据核查，可选的框架迭代会试用新维度并重新核查。连续提问可以复用原始观察。](lantern/architecture.svg)](lantern/architecture.svg)

从 [`app.run`](lantern/framework/engine.py) 开始，沿上方四步核查已有路径。需要补充观察或尝试其他推导时，使用 [`app.evolve`](lantern/framework/evolution.py)。模型可以[从原文提取证据或给候选规则排序](lantern/framework/adapters.py)，每个候选仍要通过领域规则的核查。通用 Agent 通过 [`AgentRuntime.project`](lantern/framework/runtime.py) 把动态能力唤醒、轴与规则快照和一次投影接成运行时闭环，能力在投影中发生变化时会暂停并要求重新核查。

## 读到不同的回答，下一问会变吗

框架从核查记录中找出缺口，再用登记过的原理和参考记录生成可区分不同解释的问题。只改变自动选中的第一个读数，下一问就从 `od280_od315` 换成了 `flavanoids`。运行 `python -m lantern.feedback_study --paired` 可离线复现。

在三组公开数据的 493 条留出记录中，最多提问三次，固定组答对 336 条，反馈组答对 388 条。也有 26 条从对变错。**参考记录全票一致也可能误判。** 参考票数不会替代正式核查。见[选问机制与反例](lantern/FEEDBACK.md)、[固定的检验约定](lantern/FEEDBACK_PROTOCOL.md)和[接入方式](lantern/FRAMEWORK.md#按实际核查缺口追问)。

## 只剩一种答案，还能怎样追问

某条酒样的 43 张参考票全投给了同一类别。暂时搁置第一问，保持后两问不变，另外两类各有 25 条和 2 条重新符合条件。框架在这批记录上选出原路径没用过的酒精度。读完这一项，符合条件的 22 条记录中，原类别一条也没有。框架保留原票数，同时提示复核。

运行 `python -m lantern.review_study` 可比较这种复查和直接用完整参考表选问。在 807 次图块一致判断中，前者标出 9 次误判中的 8 次，也标出了 17 次正确判断。酒样回顾中，后者找出了更多错误。见[两组新材料、反例与边界](lantern/REVIEW.md)和[复查接口](lantern/FRAMEWORK.md#复查一致票)。

## 读数已经到手，还能看出新的关系吗

同一批模拟望远镜记录走过相同的问答路径。回看两个已读数值，在小角度组，距离较远时原判断的误判率从 10.95% 降到 8.25%。在大角度组，误判率反而从 18.43% 升到 27.30%。距离与误判率的关系随角度改变了。

`policy.reproject(session)` 可以在不新增读取的情况下检验这类关系。两份新材料的复查后结果一好一坏，不能把交互一律当成改善。见[独立检验和反例](lantern/INTERACTION.md)及[调用示例](lantern/FRAMEWORK.md#不增加读取的重新投影)。

## 把关系放回灯芯，会看见什么

在一组构造记录里，单看任一项或任意两项，原判断都恰好错一半。把第三项的高低保留下来，前两项的关系在两组中恰好相反。`table.relation().project(1).project(2).project(3)` 可以逐次比较，`trace()` 能回看每一步。运行 `python -m lantern.recursion_study --paired` 可离线复现。

高阶关系需要额外检验。两份新材料均沿用原估计，卫星资料的回顾中有三条路径通过了三阶检验。见[三阶关系、对照与停止条件](lantern/RECURSION.md)。

关系确定后还可以问，哪些条件只是改变幅度，哪些条件决定方向。`reduce_conditions` 分别计算精确值、正负零和经验证的正负零。它同时给出固定条件集和可提前停止的查询树。构造数据和公开资料的结果见[条件精简研究](lantern/CONDITIONS.md)。

条件候选可以选择性接入复查预算。`ConditionReviewLink` 把一个已验证候选映射到一个复查报价，`ReviewBatch.plan_conditions` 只用候选收益改变排序，实际读取成本仍取报价。问题文本不一致或搜索未完成时，默认回到原复查计划，严格模式则不返回半截分配。详见[条件预算接入约定](lantern/CONDITION_BUDGET_PROTOCOL.md)。

## 只有一次复查机会，给谁

甲组过去四次错了三次，现有追问一次也没有发现。乙组错了两次，两次都能通过追问发现。按出错频率会先看甲，按追问能发现的错误数会先看乙。运行 `python -m lantern.budget_study --paired`，可看到框架在读下一项之前作出选择。

在一份独立的数值分类检验里，同样多读 126 项，两种策略分别发现 3 次和 6 次错误，也分别误报了 1 次和 31 次。如何选择取决于一次漏报、误报和读取各有多大代价。查看[分配接口](lantern/FRAMEWORK.md#跨对象分配复查预算)和[三份材料与漏报分析](lantern/BUDGET.md)。

## 留下两项观察，能发现哪种错误

甲和乙分别数到 11 箱，丙逐册数到 132 册。若每箱 12 册，三条路径都支持同一个答案。默认精简保留甲乙。要求核对装箱前提时，框架改留甲丙。两组都用两项观察，后者的重读成本从 2 增至 3。

**甲乙可以互相检查箱数，甲丙能把按箱换算和实际册数对照。** 在同一会话里改变核对要求，丙的读数会重新启用，无需再读一遍材料。若还要求脱离装箱换算后仍能用两份原件互证，当前三份材料就不够了。

运行 `python -m lantern.premise_demo` 做离线对照，或查看[如何声明核对要求](lantern/FRAMEWORK.md#精简时保留指定的核对能力)与[两次材料修订的实调结果](lantern/AGNES_EXPERIMENT.md#精简后能发现哪种分歧)。

## 只够试一次，先试哪组维度

在虚构的图书调拨记录里，东区签收 6 箱，西区 5 箱。计算册数和归档页数都要用到箱数。封签还写着“最终签收合计 11 箱”。如果只让册数改用合计，页数仍需要两份分区数。**两条推导一起换，才有机会同时省下两个分区数。**

在仓库根目录运行以下命令。离线回放只依赖 Python 标准库，已用 Python 3.12 验证。

~~~sh
python -m lantern.agnes_experiment --mode minimal --split-rules
~~~

四种设置都得到 **132 册、3 页**。读取五项观察，最终保留签收册数、封签合计和每页行数三项。签收台与仓库仍是两处独立来源。

| 试用范围 | 复用纯运算 | 候选核查与最终复算 | 摘要重建 | 合计核查 | 搜索完成 |
|---|---|---:|---:|---:|---|
| 只试第一组 | 关 | 23 | 9 | 32 | 否 |
| 试完三组 | 关 | 43 | 16 | 59 | 是 |
| 只试第一组 | 开 | 12 | 9 | 21 | 否 |
| 试完三组 | 开 | 12 | 16 | **28** | 是 |

**在这个例子里，试完三组只需 28 次规则核查，比原先只试一组的 32 次还少。** 原因是多个方案都要做相同的计算。例如东区和西区的数量没有变化，求和只需核查一次。每个方案仍要检查来源和冲突，最终精简的结构还要独立复算。表中统计的是规则执行次数，耗时和模型请求数另计。

详见[试用顺序和最优性的边界](lantern/FRAMEWORK.md#只够试一次先试哪一组)、[如何声明纯运算](lantern/FRAMEWORK.md#在一次搜索中复用纯运算)和[四组实验记录](lantern/AGNES_EXPERIMENT.md#同一运算要核查几次)。

## 继续探索

| 目的 | 离线命令 |
|---|---|
| [检查精简后还能否绕开共同前提核对答案](lantern/FRAMEWORK.md#共同前提诊断) | `python -m lantern.premise_demo` |
| 比较不同搜索策略如何处理缺证和冲突 | `python -m lantern.agnes_experiment` |
| 对同一份材料连续换问题 | `python -m lantern.agnes_experiment --mode wake` |
| 为多个问题合选一组可复算的观察 | `python -m lantern.agnes_experiment --mode distill` |
| 运行完整测试 | `python -m unittest discover -s lantern -t . -p "test_*.py"` |

接入真实模型前请查看[配置](lantern/FRAMEWORK.md#agnes-模型配置)与[各模式的请求上限](lantern/AGNES_EXPERIMENT.md#复现)。实调可能产生费用。
