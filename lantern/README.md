# Lantern 框架与通用 Agent 指南

这是 Lantern 包目录的详细入口。根目录 README 适合快速了解项目和启动 CLI，本文件说明领域建模、投影接口、动态能力和审计边界。

## 环境与入口

项目使用 Python 3.10 及以上版本，核心代码只依赖标准库。仓库没有把模型服务设为运行前提。最小 CLI 可以在没有模型密钥的环境中执行。

    python -m lantern --help
    python -m lantern init --workspace . --state-dir .lantern/cli
    python -m lantern approve --workspace . --state-dir .lantern/cli --actor local-user
    python -m lantern run --workspace . --state-dir .lantern/cli --path lantern --actor local-user
    python -m lantern status --workspace . --state-dir .lantern/cli

CLI 内置的 workspace.list 只读工具用于展示 Agent 的完整生命周期。模块发现、审批、执行、保存和下一次恢复都通过同一 bundle 完成。审批记录会进入 bundle 供审计，但恢复后默认重新要求授权，因此 run 命令需要提供 actor。保存 bundle 的命令会卸载活动模块，避免跨进程留下未重新审批的能力。

## Lantern 的基本对象

| 对象 | 作用 |
|---|---|
| Axis | 一个可以从材料直接读取的问题和读取成本 |
| Field | 领域中的单位、角色和对象范围 |
| Principle | 学科依据、适用条件、预期和反驳条件 |
| Operator | 对输入角色和单位执行的确定运算 |
| Rule | 绑定输入、输出、推导和验证的可审计关系 |
| Task | 一个对象、材料版本、目标和核查要求 |
| Observation | 一次带状态和来源的原始读取 |
| Plan | 目标反推得到的读取路径和缺口 |
| Result | 经过投影、验证、审计和停止判断的结果 |
| Memory | 可在同一对象版本内复用的已验证摘要 |

最小领域可以直接从轴开始。

    from lantern import Axis, Lantern, Task

    app = Lantern(
        (Axis("amount", "记录中的数量是多少？"),),
        version="demo-v1",
    )
    result = app.run(Task("sample-1", ("amount",)), {"amount": 3})
    print(result.answers)

需要新结果时，应登记规则和依据，或使用 Lantern.from_types 按 Field 和 Operator 组合。规则回调只能看到声明过的输入，不能从闭包读取隐藏材料。模型可以帮助提出候选规则，正式规则仍需要本地验证和领域负责人审查。

## 投影循环

一次运行把目标反推到原始轴，再在每轮中执行以下步骤。

| 阶段 | 约束 |
|---|---|
| 观察 | 只读取可达轴，同一字段在一次运行内最多读取一次 |
| 投影 | 用当前对象和材料版本形成可用维度 |
| 交叉 | 只有前提齐全的规则才能进入候选 |
| 生成 | 试用已登记的规则和可反驳的候选 |
| 验证 | 检查适用范围、推导值、来源和竞争路径 |
| 精简 | 只用已接受关系重建目标 |
| 复算 | 清除工作值后，从原始观察和规则重新投影 |
| 停止 | 目标已满足，或触及证据、预算和搜索边界 |

app.plan 只规划路径，不读取材料和调用模型。app.run 执行一次完整投影。app.evolve 试用由审视阶段产生的新维度，版本变化后会重新核查，而不会直接继承旧结论。

## 条件候选与复查预算

条件精简结果可以进入复查预算，但它只改变已登记报价的排序，不改变原答案和读取器行为。当前身份绑定的推荐写法如下。

    candidate = reduction.candidate("direction", value=2.0, cost=1)
    batch = policy.prepare(sessions)
    link = batch.link(0, candidate)
    plan = batch.plan_conditions(1, (link,))

候选、来源范围、复查批次、报价路径和问题文本会共同形成身份指纹。映射失效、批次变化、问题变化或搜索超过上限时，默认回到完整的原复查计划，并公开 strategy、fallback 和 fallback_reason。严格模式会返回空选择，避免把半截分配当成最优结果。

直接构造 ConditionReviewLink 仍保留旧接口兼容性。它没有绑定 ReviewBatch 时，不具备 batch.link 提供的同等级过期保护。新代码应优先通过 ReviewBatch.link 创建链接。

## Agent Runtime

AgentRuntime 是 Lantern 内核和通用 Agent 之间的运行时桥。

| 对象或接口 | 责任 |
|---|---|
| AgentTask | 目标、工作区、权限和预算 |
| ToolSpec | 工具 schema、权限、成本、超时和副作用 |
| ActionProposal | Agent 提出的一个可审计行动 |
| ReadOnlyToolRegistry | 校验并执行只读工具 |
| AgentState | 当前阶段、预算、行动和事件 |
| AgentRuntime.project | 唤醒能力、冻结领域快照、执行 Lantern 投影并写入事件 |
| JsonStateStore | 保存和恢复验证过的 runtime bundle |

Agent 的阶段会在 understand、plan、authorize、act、observe、verify、ask_user、pause 等状态间移动。工具执行前会再次检查权限、预算、schema、工具版本和能力代次。相同输入和相同工具结果可以生成确定性的事件轨迹，结果导出包含结果指纹和投影记录。

投影接口可以使用显式领域，也可以请求动态能力。

    result = runtime.project(
        Task("sample-1", ("answer",)),
        capabilities=("time",),
        axis_keys=("time.when",),
        facts={"time.when": "2026-12-20"},
    )

动态模块发生变化时，runtime 会把结果标记为 stale 并进入 pause。旧快照仍可回放，但不能静默当作新能力下的正式结果。

## DSH 自动插拔

DynamicModuleSpec 是 DSH 风格能力包的声明。它可以描述依赖、提供的能力、权限、只读工具、轴、规则、来源、成本、风险和自动插入策略。DynamicModuleManager 负责发现、审批、插入、休眠、卸载、依赖恢复和清理。

    registry = ReadOnlyToolRegistry()
    axes = DynamicAxisCatalog()
    modules = DynamicModuleManager(registry, axes)
    modules.discover(
        DynamicModuleSpec(
            "time-module",
            "1",
            provides=("time",),
            axes=(Axis("time.when", "when did it happen"),),
            tools=(ToolSpec("time.read", "1", permissions=("workspace.read",)),),
        ),
        {"time.read": read_time},
    )

模块只能在被请求的能力边界内激活。sleep 或 unplug 会撤销该模块拥有的工具、轴和规则。模块变化会递增 generation，Agent 在提案和执行边界都检查代次。清理失败会撤销已登记能力并记录事件，避免半卸载模块重新暴露。

当前 DSH 接口只允许只读工具和 Lantern 轴、规则贡献。文件写入、长期记忆写入和外部 Git 操作需要额外的授权与回滚协议。

## 模型适配

framework/adapters.py 把文本读取和模型提议限制在数据接口内。模型输出可用于提取证据、排序规则候选或提出追问，不能直接写入 Rule、Axis 评分或正式答案。

Agnes 提供真实模型的最小自检。

    python -m lantern.agnes check --model agnes-3.0-flash

正式任务建议把模型请求封装为可替换的 reader 或 proposer，并保留模型响应的外部审计记录。密钥、服务地址和真实材料不应提交到仓库。

## 目录结构

    lantern/
      framework/       Lantern 内核、Agent Runtime、DSH 和状态存储
      tests/           unittest 测试包
      cli.py           python -m lantern 的命令行入口
      __main__.py      模块执行入口
      architecture.svg 运行架构图
      FRAMEWORK.md     设计与接入细节
      DSH_INTEGRATION.md
      AGENT_KNOWLEDGE_ARCHITECTURE.md
      SYSTEM_AUDIT.md
      ROADMAP.md

## 测试与检查

    uv run --no-project python -m unittest discover -s lantern/tests -t . -p "test_*.py" -q
    python -m compileall -q lantern
    git diff --check

测试包覆盖 Lantern 规则、观察与复算、条件预算、身份指纹、Agent 状态机、动态模块、CLI 和 bundle 恢复。当前基线为 496 项测试。新增测试应放入 lantern/tests，并通过相对导入共享测试支持代码。

## 进一步阅读

- [设计与接入指南](FRAMEWORK.md)
- [Agent 知识库架构](AGENT_KNOWLEDGE_ARCHITECTURE.md)
- [Agent 投影桥](AGENT_PROJECTION_BRIDGE.md)
- [DSH 自动插拔接入](DSH_INTEGRATION.md)
- [条件预算协议](CONDITION_BUDGET_PROTOCOL.md)
- [系统自审](SYSTEM_AUDIT.md)
- [通用 Agent 路线](GENERAL_AGENT_ROADMAP.md)
- [后续路线](ROADMAP.md)
- [模型实验记录](AGNES_EXPERIMENT.md)

## 当前边界与下一步

当前实现提供可复算的推理内核、只读 Agent 运行时、动态能力生命周期、审批边界和本地状态恢复。它还没有把写工具、外部身份验证、多 Agent 调度或真实数据集评估纳入默认路径。后续接入应先保持每个工具、模块、轴和规则的来源、代次、权限及结果指纹可回放，再扩展执行能力。
