# 灯笼认知框架

**[框架设计与接入指南](FRAMEWORK.md)**　·　[统一入口](framework/engine.py)　·　[接口定义](framework/contracts.py)　·　[AI 适配器](framework/adapters.py)　·　[Agent 知识库架构](AGENT_KNOWLEDGE_ARCHITECTURE.md)　·　[Agent 投影桥](AGENT_PROJECTION_BRIDGE.md)　·　[通用 Agent 路线](GENERAL_AGENT_ROADMAP.md)　·　[DSH 自动插拔接入](DSH_INTEGRATION.md)　·　[系统自审](SYSTEM_AUDIT.md)

先登记可观察的维度和有依据的运算，再声明需要回答的问题。框架从目标反推可行路径，沿不同的维度提问，交叉核查结论。**骨架可以随着问题生长，也可以在理解加深后精简。** 核心只依赖 Python 标准库。

## 框架架构

[![从反推路径、按需观察、投影交叉到核查的循环，以及可选的新维度试用、精简复算和跨问题记忆](architecture.svg)](architecture.svg)

| 图中位置 | 执行内容 | 实现 |
|---|---|---|
| 01 反推路径 | 按角色、单位和对象组合规则，找出候选路径及缺口 | [bindings.py](framework/bindings.py) · [routes.py](framework/routes.py) |
| 02–04 单次推理 | 读取事实或原文，检查适用条件、竞争路径与来源，缺证时尝试换路 | [engine.py](framework/engine.py) · [adapters.py](framework/adapters.py) |
| 05 审视与扩展 | 找出共同前提与缺失字段，仅用已登记的运算提出新维度 | [reflection.py](framework/reflection.py) |
| 06 试用与取舍 | 不同版本共享原始观察和预算，各自重新推导，冲突时撤回选择 | [evolution.py](framework/evolution.py) · [joint.py](framework/joint.py) |
| 06 重复计算 | 同一次搜索内可复用已声明的纯运算结果，各版本分别检查来源与分歧 | [bindings.py](framework/bindings.py) · [engine.py](framework/engine.py) |
| 07 精简与复算 | 合选原始观察、折叠中间步骤，结构改变时独立复算 | [reduction.py](framework/reduction.py) |
| 07 保留指定核对能力 | 检查共同前提和出处，比较满足要求的观察集合，复算后再查一遍 | [premises.py](framework/premises.py) · [preservation.py](framework/preservation.py) |
| 停止与追问 | 有缺口时从已试路径中找出下一步需要的观察 | [followup.py](framework/followup.py) |
| 反馈选问 | 从核查缺口出发，在有依据的候选中选择能改变参考分布的问题 | [contrast.py](framework/contrast.py) · [三组盲测与反例](FEEDBACK.md) |
| 一致票复查 | 追溯每类在哪一步消失，暂时撤去一个原始字段，再用其他字段检验原判断 | [challenge.py](framework/challenge.py) · [接入指南](FRAMEWORK.md#复查一致票) · [图块与雷达检验](REVIEW.md) |
| 复查预算 | 用单独校准的历史记录比较潜在收益和代价，先安排各对象的复查，再读取新材料 | [budget.py](framework/budget.py) · [接入指南](FRAMEWORK.md#跨对象分配复查预算) · [三组检验](BUDGET.md) |
| 重新投影 | 在已读数值上比较单项切分、两项相加和交互，保留原判断及证据来源 | [interaction.py](framework/interaction.py) · [接入指南](FRAMEWORK.md#不增加读取的重新投影) · [交互检验](INTERACTION.md) |
| 关系的递归投影 | 保留尚未比较的条件，逐次取差，按原计数展开。每一阶与去掉该阶的对照比较 | [relations.py](framework/relations.py) · [接口](FRAMEWORK.md#让关系继续投影) · [七份资料与边界](RECURSION.md) |
| 条件精简 | 区分精确差值、方向和经过验证的方向，找出固定子集与自适应查询树 | [conditions.py](framework/conditions.py) · [接口](FRAMEWORK.md#哪些条件可以暂时不问) · [精简研究](CONDITIONS.md) |
| 条件候选接入复查预算 | 把已验证的条件候选显式映射到复查报价，只改变候选排序，不读取新事实。映射失效或搜索未完成时默认回到原复查计划 | [budget.py](framework/budget.py) · [接入约定](CONDITION_BUDGET_PROTOCOL.md) · [复查预算研究](BUDGET.md) |
| 连续提问 | 限定同一领域版本、对象和材料修订，跨问题复用读数并重新核查 | [session.py](framework/session.py) · [distillation.py](framework/distillation.py) |

### 怎样选择迭代策略

`app.run` 使用当前领域。需要扩展时调用 `app.evolve(..., strategy=...)`。表中各策略共用核查规则，模型可以参与提取和排序。

| 策略 | 适用问题 | 取舍方式 |
|---|---|---|
| `greedy`（默认） | 能否尽快补出缺失答案 | 逐步采纳能增加答案的候选 |
| `joint` | 几项改动合用才有收益吗 | 比较初次审视得到的候选及其并集 |
| `adaptive` | 取得新答案后，会出现哪些新路径 | 取得进展后再次审视，保留其他分支 |
| `minimal` | 答全后能否减少最终证据 | 先估算各目标共同需要的观察，项数和成本相同时优先复用已有读数，再按实际核查结果选证 |

**答案已核实，搜索仍可能没做完。** 对后三种策略，分别查看 `outcome.stop` 与 `outcome.comparison.optimal`。例如 `resolved` 与 `False` 可以同时出现。试用预算用完时，尚未核查的方案仍可能更省或暴露冲突。详见[只够试一次，先试哪一组](FRAMEWORK.md#只够试一次先试哪一组)。

## 模型接入与离线回放

在仓库根目录运行 `python -m lantern.agnes_experiment --mode minimal --split-rules` 可以离线比较一次试用与完整搜索，以及[复用纯运算](FRAMEWORK.md#在一次搜索中复用纯运算)前后的开销。去掉 `--split-rules` 可比较答全即停止与[答全后继续精简](FRAMEWORK.md#答全后继续精简)的区别。

已接入 [Agnes 中国站](FRAMEWORK.md#agnes-模型配置)，默认模型为 `agnes-3.0-flash`。在项目根目录运行 `python -m lantern.agnes check` 可用两次短请求通过 `AgentRuntime.project()` 自检。普通框架调用仍默认离线。

[查看 Agnes 实调记录与原文证据](AGNES_EXPERIMENT.md)。同一批虚构图书调拨材料分别交给模型直接作答、提取证据和排列规则优先顺序。用 `python -m lantern.agnes_experiment` 可离线回放十条实测观察，比较三种搜索策略。加 `--mode evidence` 会重新请求模型，可能产生费用。

[补证实验](AGNES_EXPERIMENT.md#补证实验)中，多轮搜索从一条未采纳的路径找回了关键问题。模型只读取一份新模板，程序重新核查后补出了原先未知的页数。

[同一份材料换问题](AGNES_EXPERIMENT.md#同一份材料换问题)展示了维度如何随问题沉睡和唤醒。运行 `python -m lantern.agnes_experiment --mode wake` 可离线观察三次连续提问。切换问题和切回原问题时，新增读取均为零。

[多个问题共用一份记忆](FRAMEWORK.md#九多个问题共用一份记忆)可以从曾被搁置的读数里重新选证。运行 `python -m lantern.agnes_experiment --mode distill` 可离线复现四项减至三项的过程，逐项遮住证据检查损失，再查看材料修订后如何发现冲突。

## 接口速查

| 要做的事 | 程序入口 |
|---|---|
| 登记可复用的领域知识 | `Lantern(axes, rules, version=...)` |
| 给出目标角色、单位和对象，让框架反推组合 | `Lantern.from_types(axes, fields, operators, targets, version=...)` |
| 从学科原理和字段角色组合新维度 | `compose(fields, operators)` 或 `schema_rules(schema, verify)` |
| 不读材料，查看依赖、备选路径和缺失的前提 | `app.plan(task)` 的 `layers`、`routes` 和 `gaps` |
| 执行观察、投影、交叉、生成、核查、精简、再投影和停止 | `app.run(task, facts, limits=...)` |
| 追溯每个结论的推导和证据来源 | `result.audit`，按需用 `Task(..., confirm=...)` 指定交叉核实项 |
| 检查不同来源是否依赖[共同前提](FRAMEWORK.md#共同前提诊断)，比较精简损失 | `app.diagnose(result, premise, origins=...)` 或 `outcome.diagnose(premise, origins=...)` |
| [保留指定核对能力](FRAMEWORK.md#精简时保留指定的核对能力)并查看代价 | `Task(..., preserve=(PremiseRequirement(goal, premise),), origins=...)`，查看 `outcome.preservation` 或 `session.distill(task).preservation` |
| 检查现有结构缺少哪些解释角度 | [结构审视与新维度猜想](FRAMEWORK.md#三结构审视与新维度猜想) · `app.reflect(task)` 或 `app.reflect(task, result)` |
| 采用候选维度并保留旧框架 | `app.expand(report, version=...)` 返回新领域，随后调用新领域的 `run` |
| 在总预算内自动试用候选，保留能增加答案的改动 | [自动试用与取舍](FRAMEWORK.md#四自动试用与取舍) · `outcome = app.evolve(task, reader=reader)` |
| 比较不同维度数量下能回答的目标和权重 | [联合搜索与取舍](FRAMEWORK.md#联合搜索与取舍) · `outcome = app.evolve(task, reader=reader, strategy="joint")` |
| 每次取得新答案后重新审视，同时保留其他可选路径 | [多轮审视与回溯](FRAMEWORK.md#多轮审视与回溯) · `outcome = app.evolve(task, reader=reader, strategy="adaptive")` |
| 替换已有推导，比较最终需要的全部原始观察 | [答全后继续精简](FRAMEWORK.md#答全后继续精简) · `app.evolve(task, reader=reader, strategy="minimal")` |
| 查看实际执行的规则核查及复用次数 | `outcome.total_checks` 包含摘要重建，`outcome.reused_checks` 单列复用次数 |
| 查明哪个未回答目标还缺什么证据 | [选择下一步追问](FRAMEWORK.md#选择下一步追问) · `outcome.follow_up` |
| 从核查反馈生成区分不同解释的投影 | [按实际核查缺口追问](FRAMEWORK.md#按实际核查缺口追问) · `session.inquiry_gaps` 与 `session.investigate(contrast)` |
| 保留原始观察，换问题后重新选择有用的维度 | [维度的沉睡与唤醒](FRAMEWORK.md#维度的沉睡与唤醒) · `session = app.session(reader=reader)`，随后 `session.ask(task).focus` |
| 让多道问题共享一组原始观察，切断原会话后独立复算 | `saved = session.distill()`，成功后用 `saved.replay(task)` |
| 检验移除一项会失去答案还是失去独立核实 | `saved.without(axis)` |
| 在已核查的组合中预览不同损失容限 | `outcome.comparison.point_for(answer_loss=1)`，无需再次读材料 |
| 为当前任务精简推导结构，保留重新展开的能力 | [可恢复的结构精简](FRAMEWORK.md#五可恢复的结构精简) · `short = app.simplify(task, reader=reader)` |
| 新维度解决问题后立即精简，原始材料只读一次 | `app.evolve(task, reader=reader, simplify=True).reduction` |
| 查清哪些值被保留，哪些能重新推导 | `app.reopen(task, result.memory)` |
| 换目标，沿用同一对象同一版本的摘要 | `app.run(next_task, memory=result.memory, reader=...)` |
| 创建通用 Agent 任务和只读工具运行时 | `AgentTask`、`ToolSpec`、`ActionProposal`、`AgentRuntime` |
| 回放相同工具调用并检查权限与预算 | `ReadOnlyToolRegistry.execute(proposal, permissions=...)` |
| 导出和恢复可回放的 Agent 状态 | `AgentRuntime.export_state()`、`restore_state()` |
| 联合恢复 Agent 与动态模块状态 | `AgentRuntime.export_bundle()`、`restore_bundle()` |
| 通过状态存储保存和恢复运行时 bundle | `AgentRuntime.save_bundle()`、`restore_stored_bundle()` |
| 保存公开的投影回放轨迹和结果指纹 | `ProjectionRecord`、`projection_completed` 事件 |
| 校验工具输入和输出契约 | `ToolSpec.input_schema`、`ToolSpec.output_schema` |
| 按需插入、休眠、卸载和热替换只读能力 | `DynamicModuleSpec`、`DynamicModuleManager` |
| 按需登记和撤销动态 Lantern 规则 | `DynamicRuleCatalog`、`DynamicModuleSpec.rules` |
| 导出并重新校验动态模块生命周期 | `DynamicModuleManager.export_state()`、`restore_state()` |
| 原子保存公开运行时状态并校验摘要 | `JsonStateStore` |
| 在动态能力上执行一次有版本的灯笼投影 | `AgentRuntime.project(Task(...), capabilities=...)` |

在项目根目录运行 `python -m unittest discover -s lantern -t . -p "test_*.py"` 可离线检查完整框架和实测记录回放，不请求真实模型。

`AgentRuntime.project()` 是通用 Agent 与灯笼内核之间的运行时桥。它先按需唤醒能力或轴提供模块，再把当前轴和规则集合编译成不可变领域快照，最后执行 `Lantern.run()`。投影期间若动态模块发生插拔、休眠或热替换，结果事件会标记为 `stale`，Agent 进入暂停状态，等待重新投影。

## Agent 代码分层

Agent 运行时按职责拆分为几个模块，`framework/agent.py` 保留为兼容入口。

| 文件 | 职责 |
|---|---|
| `agent_contracts.py` | 任务、工具、模块、事件和可回放状态的数据契约 |
| `tool_schema.py` | 受限 JSON-like 输入输出 schema 定义与值校验 |
| `tool_runtime.py` | 只读工具注册、权限检查、预算检查和确定性回放 |
| `dynamic_modules.py` | DSH 生命周期、轴目录、规则目录和领域快照编译 |
| `runtime.py` | Agent 状态机、行动执行、状态恢复、bundle 恢复和 `project()` 投影桥 |
| `state_store.py` | 公开 JSON 状态的原子落盘和摘要校验 |
| `agent.py` | 旧导入路径的兼容门面 |

上层通过 `framework` 包导出稳定接口。下层模块之间沿单向依赖连接，数据契约不依赖运行时，兼容门面也不承载业务逻辑。

## 历史实验与专用算法

**第八轮 · 未来的问题还不知道，该保留什么？** [阅读天平、企鹅跨年对照与选问实验](FUTURE.md)。`ThresholdSpace` 保留旧问题，控制新阈值下最多需要回查多少条记录。扩容时可以要求新编号始终能还原旧编号。`QuestionBank` 比较固定选题和边答边问各需要准备多少题、实际问多少题。

**第七轮 · 精简以后，换一个问题还能展开吗？** [阅读实验记录、反例与停止条件](TRANSFER.md)。同一组天平摆放先后面对换重量、改右距和改左距的追问。`Reprojection` 检查旧摘要还足以回答什么，有分歧时按需回查。记录也比较了提前更新和答完再精简各需要多少次读取。

**第六轮 · 不同路径得出相同答案，还要检查什么？** [回放共同误判与校准实验](../work/lantern-audit.html)，或阅读[前提、反例与适用边界](AUDIT.md)。`FieldPlan.audit` 枚举与已有读数相容的答案，也可以查找能够独立支持结论的最少读数。输入范围改变后，`read` 可以沿用已核实的读数并重新判断。

**第五轮 · 组合关系与按需读取。** [亲手改变天平的重量和距离](../work/lantern-cycles.html)，或查看[循环过程、对照结果与失败案例](CYCLES.md)。`refine` 允许把有依据的中间量再用于新问题，并回到仍有歧义的训练样本寻找补充问题。`FieldPlan` 在有限取值范围内检查某项读数是否还可能改变结论。

**第四轮 · 保留多少个维度才够用？** [动手调节允许的准确率损失](../work/lantern-balance.html)，或查看[选择方法、测试得失与 Python 示例](BALANCE.md)。`balance` 比较整组投影，默认选验证正确率最高的最小组合。原来的初始问题也可以被替换或删去。

**第三轮 · 独立的轴如何产生有用的交叉？** [动手切换两个方向](../work/lantern-intersection.html)，或阅读[原理、证据、限制和复现步骤](THEORY.md)。程序先按学科依据、测量对象和适用条件构造候选，再检验它能否解释原来分不清的样本。自动发现现在需要 `Schema`。只列单位不足以确定两个量之间可以建立什么关系。

[第二轮交互报告](../work/lantern-study.html)和[发现、检验与失败案例](EXPERIMENTS.md)保留为历史记录。下文是第一轮可以完整枚举的起点。

把同一份材料放在灯芯。沿不同骨架提问，每次只取一种与任务有关的信息。下一次看哪里，取决于刚刚看到了什么。

**原型先选保留的问题，再按样本决定提问顺序。** 它在模型外部工作，允许人设计投影维度、让模型从原文中找依据，再由程序比较不同组合与提问顺序。它没有修改模型权重，也不预设所有思维活动都具有同一种数学结构。

## 一次可以算清楚的实验

假设一张面票只能指定面馆或商户联盟中的一方负责结算。按这个虚构集市的规则，摊主只在指定方今天能结算时收票。先忽略有效期。四条观察轴分别是指定方、面馆状态、联盟状态、纸票或电子票。每条轴有两种结果，16 种组合等权。

第二问会随第一问的答案改变。

~~~text
                 谁负责这张票的结算？
                    /            \
                  面馆          商户联盟
                   ↓                ↓
             面馆能结算吗？   商户联盟能结算吗？
              /        \         /         \
             能        不能      能         不能
             收        不收      收         不收
~~~

单独知道指定方时，“收”和“不收”仍然各占一半。这一问的价值在于确定第二问。只允许问一次时，询问面馆或联盟的状态反而更有用。

| 每张票的最多提问次数 | 最佳固定组合 | 只看下一问的收益 | 考虑剩余各步 |
|---|---:|---:|---:|
| 0 | 8/16 | 8/16 | 8/16 |
| 1 | 12/16 | 12/16 | 12/16 |
| 2 | 12/16 | 12/16 | 16/16 |
| 3 | 16/16 | 12/16 | 16/16 |

表中是按已知联合分布、必须二选一时的正确数。固定策略枚举预算内全部子集，取其中最好的。只看一步的策略在没有立即收益时停止。若规则改为只看面馆，或者要求双方都能结算，两问下最佳固定组合和自适应策略均答对 16 种。

这是对人为规则的穷举，规划和评分使用同一已知分布。它说明这种结构下存在自适应优势。要估计模型对新问题的表现，需要独立测试集。

## 怎样把自我追问变成算法

| 灯笼里的概念 | 可执行的定义 |
|---|---|
| 灯芯 | 一份输入材料和一个可以评判的目标，例如摊主是否会收票 |
| 一根骨架 | 一个可复查的问题，带有有限答案集合和查询成本 |
| 一次投影 | 从同一材料提取一个答案及其依据，也允许找不到 |
| 投影交叉 | 在同一个对象或过程上对齐多个答案，按有依据的关系重新分组，再检验新问题 |
| 多维空间 | 一组参考案例，每行保留各维度的联合取值、目标结果和权重 |
| 汇合 | 用已有观察筛选相容案例，比较剩余结论 |
| 反观骨架 | 寻找全部维度都相同、结果却不同的案例，回到原材料查差异 |

令 S 为与当前证据相容的案例，b 为剩余预算。选择权重最大的标签时，误判风险为

~~~text
R(S) = 1 − 最大标签权重 / 总权重

V(S, b) = min(
  R(S),
  min[成本 cᵢ ≤ b] Σᵥ P(v | S, i) × V(S 中第 i 轴为 v 的案例, b − cᵢ)
)
~~~

第一项允许立即停止。第二项分别模拟每个可用问题的不同答案，再取后续误判风险的加权平均。风险相同时优先选择平均成本更低的方案。代码直接计算错误权重，避免浮点误差影响并列选择。相同材料的多种表述不会被当作彼此独立的证据反复加权。

完整搜索的分支数可能随维度急剧增加。文本适配器默认每次向前看两步，获得答案后重新规划。设置更短的前瞻可能漏掉必须联合观察才有意义的维度。精确规划基于表内的已知答案，模型漏读、误读和返回未知的概率尚未纳入代价模型。

## 怎样识别观察维度的缺口

再加入一条规则，过期票一律不收。把 32 种等权情形都放入参考表，先隐藏有效期。即使把四个问题问完，仍有 8 对案例在所有可见维度上完全相同，却有相反的结果。此时仅凭这些观察强制判断，最多答对 24 种。补上有效期后，三问以内可答对全部 32 种。

`Space.collisions()` 返回这类案例的行号、标签权重和最少错误权重。它只告诉我们哪些案例需要复查。冲突也可能来自标注错误、噪声或真实的随机性。示例中的有效期由人补入。引入新维度时，应先查原始资料，再用留出的案例验证收益。

## 本地运行

只依赖 Python 3.10 及以上版本的标准库。在包含 `lantern` 目录的项目根目录运行。当前工作区可以在 PowerShell 中执行以下命令。

~~~powershell
Set-Location -LiteralPath 'D:/探索'
& 'D:/Python312/python.exe' -B -m lantern.demo
& 'D:/Python312/python.exe' -B -m lantern.adapter
& 'D:/Python312/python.exe' -B -m lantern.intersection
& 'D:/Python312/python.exe' -B -m lantern.balance_study
& 'D:/Python312/python.exe' -B -m lantern.cycle_study
& 'D:/Python312/python.exe' -B -m lantern.audit_study
& 'D:/Python312/python.exe' -B -m lantern.transfer_study
& 'D:/Python312/python.exe' -B -m lantern.future_study
& 'D:/Python312/python.exe' -B -m unittest discover -v
~~~

以上命令依次运行规则实验、离线接口回放、独立方向交叉实验、维度选择实验、循环实验、前提检查、精简后再投影、未知问题实验和全部单元测试。第七轮和第八轮分别写入 [TRANSFER.md](TRANSFER.md) 和 [FUTURE.md](FUTURE.md)。只需重建第五轮页面时，可用 `python -m lantern.cycle_report` 回放已有的选择结果。回放中的引文已预先填写。程序不会联网，也不会调用付费模型。

## 接到其他 AI 上

模型只需要回答本轮的一个投影问题。目标结果由参考表提供，模型请求不含参考标签。使用真实案例时，投影必须能在待预测结果发生前取得。

~~~python
from lantern import Space
from lantern.demo import market

space = Space(*market())
step = space.decide({}, remaining=2)
print(step.next_axis.question)
step = space.decide({"issuer": "商户联盟"}, remaining=1)
print(step.next_axis.question)
result = space.decide({"issuer": "商户联盟", "guild": "能"}, remaining=0)
print(result.conclusion)
~~~

要读取自由文本，向 `lantern.adapter.read_text(space, source, call, budget=2)` 传入一个可调用对象。它接收包含本轮问题、候选项和材料的字典，返回解析好的 JSON 对象。可参考 [adapter.py](adapter.py) 的 `replay`。

~~~json
{"axis":"issuer","status":"known","value":"商户联盟","quote":"本票由商户联盟独立结算"}
~~~

- 缺失信息用 `unknown`，值和引文均为 `null`。未知仍消耗预算，不会被当成否定。
- 原文冲突用 `conflict`，选项未覆盖用 `outside`。两种情况均停止并保留引文。
- 适配器检查引文确实出现在原文中。引文是否支持所选答案还需要语义核验。
- `Decision.conclusion` 仅在剩余参考案例的标签一致时输出，否则返回 `None`。这是表内一致性，无法保证现实一定如此。实验为比较不同策略才强制二选一。

更换主题时，用一组 `Axis(key, question, cost)` 和 `Case(values, label, weight)` 构造新空间。各行应保留联合取值。权重可以是历史频数或明确标出的假设。开放主题可先拆出可比较的子问题，例如把“钱是什么”分成转让、结算、计价等不同情境，逐个测试，再合并各自的适用条件。

## 在普通对话中试用

以下提问方式可用于提出候选维度和验证方向。没有参考分布时，用文字说明不确定性，避免编造数值。

> 围绕我给出的主题，先说明有哪些可核查的事实，哪些观察来自同一对象或过程。尝试把不同角度的观察合起来看，即使单看其中一个角度没有预测力。为每个新关系写出所依据的学科原理、可查出处、适用条件和可能推翻猜想的观察。依据不足时指出缺什么。再提出两个会给出不同预期的解释。你有两次核查机会，第一问也可以用来决定第二问该问什么。每轮只引用能核对的材料，把推断和未知分别标明。同一条证据换个说法只计一次。最后给出当前最有依据的结论和适用边界。

## 如何验证真实收益

在独立的新材料上比较直接回答、固定角度、只看一步和两步前瞻。保持模型版本、可见资料和总预算可比。分别记录强制判断正确率、允许暂不判断时的覆盖率与错误率、引文支持率、总词元消耗和延迟。完整输入重复读取两次可能比直接回答更贵，查询次数无法直接代表推理算力。

相邻的研究方向包括 [Covert 等关于动态特征选择的工作，ICML 2023](https://proceedings.mlr.press/v202/covert23a.html) 和 [Chan 等关于大模型序贯提问的工作，NeurIPS 2025](https://papers.neurips.cc/paper_files/paper/2025/file/823a3d2cf462fb815978314023e48f65-Paper-Conference.pdf)。本原型使用有限联合表和误判风险前瞻，尚未评估研究新颖性。
