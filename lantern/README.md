# Lantern 框架与通用 Agent 指南

本文件从工程接口解释灯笼理论。根目录 README 先说明框架为什么存在，以及它与常见 Agent loop 的差异。本文件继续说明这些概念如何落到领域对象、投影过程、Agent Runtime 和 DSH 生命周期。

## 代码目录

对外接口由 [lantern](./__init__.py) 和 [lantern.framework](framework/__init__.py) 导出。下面的路径均相对于 `lantern/`。具体接口和证明见[文档导航](../docs/README.md)。

| 位置 | 职责 | 测试分组 |
| --- | --- | --- |
| [cli.py](cli.py) · [plugin_host.py](plugin_host.py) | 终端和 JSON Lines 宿主 | `tests/integration/` |
| [framework/engine.py](framework/engine.py) · [contracts.py](framework/contracts.py) | 投影、契约、路径和回放 | `tests/kernel/` |
| `framework/reasoning/` | 前提、质疑、演化与精简 | `tests/reasoning/` |
| `framework/projection/` | 投影表、决策图、网络与选问 | `tests/projection/` |
| `framework/evaluation/` | 关系、预算、条件与实验计分 | `tests/evaluation/` |
| `framework/operations/` | 提议、试用、激活与撤回 | `tests/operations/` |
| `framework/agents/` | 模块、权限、证据、协作和状态 | `tests/agents/` |
| [framework/knowledge/](framework/knowledge/__init__.py) | 实验接口 [CLIS 关系网](framework/knowledge/graph.py)、[选轴与重规划](framework/knowledge/planning.py)、[验算与自照](framework/knowledge/projection.py) | [关系](tests/knowledge/test_clis.py) · [同条件对照](tests/knowledge/test_clis_contribution.py) · [选轴](tests/knowledge/test_planning.py) · [改道](tests/knowledge/test_replanning.py) |
| [投影内核查](../docs/research/axes/CLIS_CONTRIBUTION.md) | [停止](framework/knowledge/stopping.py)、[追问](framework/knowledge/questioning.py)、[试算复用](framework/knowledge/replay.py) | [停止](tests/knowledge/test_stopping.py) · [穷举](tests/knowledge/test_stopping_oracle.py) · [追问](tests/knowledge/test_questioning.py) · [配对实验](tests/knowledge/question_cases.py) · [复用](tests/knowledge/test_case_reuse.py) · [四路对照](tests/knowledge/replay_cases.py) |
| [framework/plugin.py](framework/plugin.py) · `framework/providers/` | 插件 API 和模型适配 | `tests/integration/` |
| `discrete/` | 有限情形推理与[阈值](discrete/threshold.py) | `tests/discrete/` |
| [studies/](studies/README.md) · `examples/` · `data/` | 实验、示例和原件 | `tests/studies/` 及相应领域测试 |

从仓库根目录运行 `python -m unittest discover -s lantern/tests -t .`，只测单组时将起点改为对应子目录，例如 `-s lantern/tests/projection`。

## 一、灯笼理论的工程翻译

先读[灯笼投影理论](../docs/theory/FOUNDATIONS.md)可以了解为何这样定义投影、交叉、充分性和休眠。

Lantern 把一个信息点放到灯芯位置，把可观察问题组织成骨架，把同一材料在不同轴上的结果视为投影。

| 理论对象 | 工程含义 |
|---|---|
| 灯芯 | 当前任务、主题或需要回答的目标 |
| 骨架 | Axis、经确认的 CLIS 关系边、Principle、Rule、Operator 和来源范围 |
| 光线 | 一次观察、一次规则推导或一个候选解释 |
| 交叉点 | 对齐到同一对象或过程的联合观察 |
| 二次投影 | 对已有关系再次切分、比较或递归展开 |
| 灯罩 | 权限、预算、适用条件、来源和停止规则 |
| 顶部汇聚 | 经过验证的最小充分结构 |

“最杂”和“最简”在这里是一对工程状态。知识网络可以很复杂，最终输出却应尽量短。短表示只有在它仍能从原始观察重建，并通过必要核查时才有意义。

框架的基本公设是

1. 同一对象或过程的多个投影可以在联合记录上交叉。
2. 交叉结果可以产生关系候选，但关系必须有学科依据和可反驳条件。
3. 初始观察轴可由宿主[根据问题提出](../dsh/README.md#从用户问题生成第一批轴)。旧读数容许相反解释时，可以[从预测分歧推出新的观察条件](../docs/research/axes/AXIS_GROWTH.md)。新增推导规则需要可核查的观察、已登记原则和明确缺口。
4. 精简后的结构必须从原始观察重新推导。[首轮选轴判据](../docs/research/axes/AXIS_SELECTION.md)检查精简后还能否区分会改变判断的情形。如果使用范围扩大，需要重新检查。
5. 一个不活跃的轴可以休眠，保留来源和版本，等待新的问题唤醒。

这些公设限制了发散方向。模型可以提出候选，验证层决定候选能否进入正式结构。

## 二、Lantern loop 与其他 Agent loop

Agent loop 解决行动轨迹，Lantern loop 解决问题表示。它可以嵌入其他 loop。

| 机制 | 它主要循环什么 | 典型强项 | Lantern 的补充 |
|---|---|---|---|
| ReAct 类 | 思考、工具行动和观察 | 工具调用与即时反馈 | 把观察声明成轴，保留来源和成本，并比较多个投影视角 |
| Plan-and-Execute 类 | 计划步骤与执行结果 | 长任务分解 | 从目标反推路径，允许候选轴和规则在验证后加入或撤回 |
| Reflexion 或 Self-Refine 类 | 回答、批评和改写 | 语言层面的自我修正 | 反馈改变投影路径和追问，结果重新回到原始证据复算 |
| 图状态类 | 节点、边和状态持久化 | 流程编排与恢复 | 把轴、规则、来源和关系身份也纳入状态，而不只保存节点结果 |
| RAG 回路 | 检索、生成和引用 | 资料召回 | 把资料当作有成本的观察，检查竞争路径和缺失字段 |
| 多 Agent 投票 | 多个角色的答案 | 角色分工和意见汇聚 | 让角色围绕轴、证据和验证任务协同，避免只用多数票作为依据 |
| Lantern loop | 轴选择、投影、交叉、验证和精简 | 表示变化与可复算推理 | 让维度生长、关系身份、预算和动态能力成为显式对象 |

外层和内层可以这样组合。

    AgentRuntime
      理解目标、授权工具、执行行动、保存事件
        ↓
    Lantern
      选轴、读观察、投影、交叉、验证、精简、复算
        ↓
    AgentRuntime
      接收结果、发现过期、追问用户或继续行动

Lantern 不是对其他 loop 的替代实现。它提供一个它们通常不会单独暴露的表示层。

## 三、一次完整投影

一次投影的输入包括 Task、领域、事实或 reader、模型 proposer 和 Limits。

1. Lantern 从目标反推原始轴和可行路径。
2. 运行时只读取声明过的轴，保留状态和来源。
3. 已登记规则在前提齐全时生成中间维度。
4. 多条路径在同一对象上交叉，形成竞争解释或新维度候选。
5. 候选经过适用条件、推导值、反例和来源检查。
6. 结构审视可以提出新维度，但新维度要经过独立试用。
7. 精简器比较轴数量、读取成本、证据覆盖和指定核查能力。
8. 精简结果从原始观察重新投影，写入审计记录。
9. 目标已回答、预算耗尽或没有可验证进展时停止。

投影状态不会把一个中间值当作永久事实。每一轮都保存观察、规则、路径、来源和结果指纹。

## 四、横纵轴与新维度约束

横向目录用于领域筛选，纵向指标用于抽象提问。

- 横向可以是社会、经济、政治、计算机、人工智能或物理。
- 纵向可以是时间、空间、本质、因果、矛盾、边界、尺度或主体。
- 具体轴必须同时说明领域语义和读取问题。
- 新轴必须给出来源、适用条件、反驳条件和验证材料。
- 关系之间的关系属于二次投影，需要保留原始关系和对照路径。
- 轴数量的增加不会自动提高质量，必须比较新增覆盖和新增成本。

当前代码支持动态轴目录、模块贡献轴、按能力编译领域快照和投影期间的过期检测。横纵经纬网的自动检索、轴绩点评分、用户反馈学习和自动淘汰还没有进入默认实现。

## 五、知识库与第二种无

Lantern 中的知识库主要是投影证据层。它保存支撑投影过程和结果的描述，而不是把所有生成过的答案堆积在一起。

每条证据描述至少应能回答下面的问题。

- 观察了什么对象。
- 使用了哪一个材料版本。
- 从哪一个轴读取。
- 证据来自哪里。
- 适用范围是什么。
- 读取时的状态和不确定性是什么。
- 哪一条规则或原则使用了它。
- 哪一次投影和哪一个结果依赖它。

可以把证据和结果分成三种记录。

    EvidenceRecord
        原始材料和带来源的观察

    ProjectionRecord
        轴、规则、模块快照、输入证据和投影结果

    DerivedClaim
        由投影产生的关系或结论，以及验证和反例

结果只有在能回到 EvidenceRecord 和规则时才可以被复用。一次聊天摘要、模型自由联想或没有来源的标签只能停留在候选层。

知识库中的信息点可以沿多个轴形成投影，投影之间的关系形成派生边，关系之间再次投影形成高阶关系。

    原始证据
      ↓ 多个轴投影
    投影记录
      ↓ 交叉和规则
    派生关系
      ↓ 关系的关系
    高阶解释
      ↓ 验证和精简
    可回放结果

这也是第二种无的工程含义。复杂结构被压缩成较短的结果，但结果仍能展开到证据、规则、范围和验证步骤。它不是删除信息，也不是把未知宣布为真理。

轴的休眠状态和证据的有效状态需要分开管理。轴可以 dormant 或 unplugged，等待新的问题唤醒。证据的 lifecycle 应标记为 valid、pending、contradicted 或 superseded，观察 status 仍保留 known、unknown、conflict 或 outside。一个轴休眠不代表它的证据失效，一条证据失效也不等于整个轴必须退休。

## 六、多 Agent 协同

灯笼骨架可以按轴分工。

| Agent 角色 | 任务 |
|---|---|
| 领域 Agent | 提供某个横向领域的原则和候选轴 |
| 观察 Agent | 读取指定材料中的原始轴 |
| 关系 Agent | 对齐观察并计算交叉关系 |
| 验证 Agent | 检查来源、适用条件和反例 |
| 精简 Agent | 计算轴数量、预算、覆盖和保留能力 |
| 汇聚 Agent | 合并通过验证的结果并保留回放身份 |

协同的最低约束是共享对象、材料版本、来源范围、模块快照和结果身份。当前仓库提供单进程 AgentRuntime、只读工具注册表和 DSH 动态模块。分布式调度、跨 Agent 锁定和协调协议仍属于后续工作。

## 七、核心接口

| 目标 | 接口 |
|---|---|
| 登记可观察维度 | Axis、AxisSpec、DynamicAxisCatalog |
| 登记学科依据 | Principle、Schema |
| 登记确定运算 | Operator、Rule |
| 反推目标路径 | Lantern.plan |
| 执行观察和推导 | Lantern.run |
| 试用候选维度 | reflection、evolution |
| 精简并重新计算 | reduction、retention |
| 复查关系和关系的关系 | interaction、relations |
| 管理条件候选身份 | ConditionCandidate、ReviewBatch.link |
| 管理 Agent 任务 | AgentTask、ActionProposal、AgentRuntime |
| 动态插拔能力 | DynamicModuleSpec、DynamicModuleManager |
| 保存和检索投影证据 | EvidenceRecord、DerivedClaim、EvidenceIndex、AgentState.evidence、AgentState.claims |
| 登记轴和规则来源 | AxisSpec、RuleSpec、DynamicAxisCatalog、DynamicRuleCatalog |
| 记录轴质量和生命周期 | AxisFeedback、AxisQuality、AxisQualityPolicy、AxisQualityStore、compile_lantern 质量门控 |
| 保存和恢复状态 | JsonStateStore |

最小领域可以直接从 Axis 开始。

    from lantern import Axis, Lantern, Task

    app = Lantern(
        (Axis("amount", "记录中的数量是多少？"),),
        version="demo-v1",
    )
    result = app.run(Task("sample-1", ("amount",)), {"amount": 3})
    print(result.answers)

模型只能作为 reader 或 proposer 提供候选数据。正式规则必须通过 schema、原则、来源和本地验证。

## 八、条件预算和身份绑定

条件候选接入复查预算时，候选收益只改变已登记报价的排序，报价成本仍由复查路径决定。

    candidate = reduction.candidate("direction", value=2.0, cost=1)
    batch = policy.prepare(sessions)
    link = batch.link(0, candidate)
    plan = batch.plan_conditions(1, 1, (link,))

候选指纹、来源范围、批次指纹、路径指纹和问题文本共同防止旧映射复用。批次变化、问题变化或搜索超过上限时，默认回到完整复查计划，并公开 fallback_reason。直接构造 ConditionReviewLink 仍保留兼容性，但新代码应优先通过 ReviewBatch.link 创建。

## 九、Agent Runtime 与 DSH

AgentRuntime 把外层行动状态和内层 Lantern 投影接在一起。它记录任务、权限、提案、工具结果、模块事件和投影回放。

DynamicModuleManager 实现 DSH 风格的能力生命周期。

    discovered → staged → plugged → active
                         ↓
                    dormant / unplugged
                         ↓
                    requested 后重新唤醒

模块可以贡献只读工具、轴和规则。模块在投影中发生变化时，运行时比较前后快照并把结果标为 stale，Agent 进入 pause。恢复 bundle 时默认重新授权，旧审批记录只作为审计材料。

当前模块接口不允许直接写工作区、改写正式答案或写入长期记忆。写工具需要额外的身份、授权、回滚和审计设计。

## 十、运行、测试和继续阅读

    python -m lantern --help
    python -m lantern run --workspace . --state-dir .lantern/cli --path . --actor local-user
    python -m lantern project --axis amount="what is the amount" --goal amount --fact amount=3
    uv run python -m lantern model-project --workspace . --document source=README.md --axis summary="what is this document about" --goal summary --model agnes-3.0-flash
    uv run python -m lantern architecture
    '{"operation":"describe"}' | uv run python -m lantern.plugin_host
    uv run --no-project python -m unittest discover -s lantern/tests -t . -p "test_*.py" -q
    python -m compileall -q lantern

- [从哲学到工程应用](../docs/design/PHILOSOPHY_TO_ENGINEERING.md)
- [Projection Plugin 接入](../docs/guides/PLUGIN.md)
- [架构与模块规范](../docs/design/ARCHITECTURE.md)
- [理论实验与交叉关系](../docs/research/experiments/THEORY.md)
- [设计与接入指南](../docs/guides/FRAMEWORK.md)
- [投影如何递归组合](../docs/research/projection/PROJECTION_COMPOSITION.md) · [选问成本的数学论证](../docs/research/projection/PROJECTION_COST.md) · [分层复核实测](../docs/research/projection/COMPOSITION_STUDY.md)
- [Agent 知识库架构](../docs/design/AGENT_KNOWLEDGE_ARCHITECTURE.md)
- [Agent 投影桥](../docs/design/AGENT_PROJECTION_BRIDGE.md)
- [DSH 自动插拔接入](../docs/guides/DSH_INTEGRATION.md)
- [DeepSeek Harness 可链接插件](../dsh/README.md)
- [通用 Agent 路线](../docs/project/GENERAL_AGENT_ROADMAP.md)
- [系统自审与迭代计划](../docs/project/SYSTEM_AUDIT.md)
- [下一步路线](../docs/project/ROADMAP.md)

当前实现提供可复算的投影内核、只读 Agent Runtime、动态能力生命周期、审批边界和本地状态恢复。写工具、外部身份验证、多 Agent 调度、轴质量自动学习和固定数据集评估仍需要独立协议和实验。
