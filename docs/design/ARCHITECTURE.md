# Lantern 架构与模块规范

本文是代码目录、插件边界和文档入口的单一架构说明。理论讨论保留在专题文档中，代码职责以本文件和 `lantern.architecture.architecture_manifest()` 为准。

## 目标边界

Lantern 是宿主 Agent 内部的投影和证据内核。宿主 Agent 负责对话、任务分解、外部工具、身份权限和最终行动。Lantern 负责把一个主题转换成可观察的轴、可验证的规则、带来源的证据和可回放的结果。

## 总体架构

```mermaid
flowchart TB
    H[宿主 Agent\n对话 · 任务 · 工具 · 行动]
    C[Host Adapter\nPython · CLI · JSON Lines]
    P[ProjectionPlugin\nManifest · Request · Response]
    L[AgentRuntime\n状态 · 权限 · 事件 · 回放]
    D[DynamicModuleManager\nDSH 自动装载 · 审批 · 快照]
    K[Lantern Kernel\n目标反推 · 观察 · 规则验证 · 精简]
    A[Axis / Rule / Principle\n轴 · 规则 · 学科依据]
    M[ModelProvider\n宿主模型或 Agnes]
    S[SourceProvider\n显式材料和 reader]
    E[Evidence Layer\nEvidenceRecord · DerivedClaim · EvidenceIndex]
    Q[Quality Layer\nAxisFeedback · AxisQualityStore]
    T[State Store\nProjection bundle · JsonStateStore]
    V[人工复核\n候选内容 · 来源 · 变更摘要]
    G[CLISGraph\n概念 · 关系 · 版本]
    B[CLISPlan\n候选路径 · 共同依赖 · 读取预算]
    U[可选的动态重规划\n剩余路径 · 剩余预算]
    F[可选的停止检查\n联合复算 · 中间量冲突]
    J[可选的逐项追问\n单轴翻转 · 预算内的证明路径]
    W[本次投影的试算表\n严格匹配完整取值]
    R[CLISProjection\n行为验算 · 最多两层自照]

    H --> C
    C --> P
    H -->|节点与边候选| V
    V -->|人工确认| G
    G -->|已绑定规则与边版本| P
    G -->|可选 · 预先规划| B
    Q -->|可用轴| B
    B -->|读取优先级| P
    B -->|预计依赖与费用| R
    B -->|首轮计划| U
    K -->|本轮失效项与实际来源| U
    U -->|下一轮优先轴| K
    U -->|调整记录| R
    H -->|有限取值依据与必查项| F
    K -->|实读结果与候选答案| F
    F -->|继续核查或允许停止| K
    F -->|试算记录| R
    F -->|可选 · 保存局部复算摘要| W
    W -->|同条件下复用| F
    F -->|存在反例和可查项| J
    J -->|仅建议下一项读数| K
    J -->|排序或预算预测| R
    P -->|实际支持路径| R
    H -->|行为记录| R
    R -->|修订候选| V
    G -->|审计归档| T
    P --> L
    P --> M
    P --> S
    L --> D
    L --> K
    D --> A
    K --> A
    K --> E
    L --> E
    D --> Q
    L --> T
    E --> P
    T --> C
    P --> H
```

Python 宿主可选用 [CLIS 关系网](../theory/CLIS.md)。普通投影仍可直接调用插件。知识层引用已登记的运算，按关系版本记录推导。模型可以提议候选，变更权限由宿主的人工复核通道掌握。自照给出结论或下一步，修订生效后另起一次投影。

取证前，`CLISGraph.plan` 复用 `ProjectionRequest.select_axes` 与 `Lantern.plan`，按[单项撤回判据](../research/axes/CLIS_SELECTION.md)比较候选轴集合。取证时，显式传入计划才能让 `choose_paths` 优先安排建议读数。未进入建议集合的路径仍参与原定核查。

设置 `graph.project(..., plan=plan, adaptive=True)` 时，每次投影创建独立的重规划对象。内核在一批读取和规则核查完成后传入来源编号、不可用轴、受阻边和费用。重规划只可返回合格轴的读取优先级。内核仍控制证据、冲突、预算和停止。重规划不占用行为验算后的两层自照。`trial.comparison.replans` 记录每次调整，`pending_checks` 列出待核查的替代路径。

`graph.project(..., stopping=policy)` 可单独使用，也可与重规划组合。内核先处理指定的直接读数。允许提前停止时，[停止检查](../research/axes/CLIS_STOPPING.md)用经确认可重复试算的规则核对所有目标和中间量。试算记录在 `trial.stopping`，不调用宿主模型，不写入证据。

仍有可能的反例时，默认沿用原路径调度。`StopPolicy` 的 `next_question="budget"` 可选择[预算内追问](../research/axes/CLIS_QUESTIONING.md)，只向内核建议下一项读数。内核重新检查该项是否仍在待查路径上、是否可负担，按实际结果更新所有路径。追问不占用行为验算后的两层自照。

显式启用 [`reuse_cases=True`](../research/axes/CLIS_CONTRIBUTION.md) 时，停止检查可以在本次投影内复用相同完整赋值的试算摘要。已读事实、支持路径与待查项仍以当前轮次为准。表不进入证据库或跨会话存储，投影结束即释放。以下时序展示共用的单次投影。

```mermaid
sequenceDiagram
    participant Host as 宿主 Agent
    participant Plugin as ProjectionPlugin
    participant Modules as DynamicModuleManager
    participant Model as ModelProvider
    participant Kernel as Lantern Kernel
    participant Runtime as AgentRuntime
    participant Store as State Store

    Host->>Plugin: ProjectionRequest
    Plugin->>Modules: 选择能力并检查权限
    Modules-->>Plugin: 轴、规则和模块快照
    Plugin->>Kernel: 编译不可变领域
    Kernel->>Model: observe 或 propose
    Model-->>Kernel: 结构化观察或候选
    Kernel-->>Runtime: Result、证据和派生结论
    Runtime-->>Plugin: ProjectionResponse
    Plugin->>Store: 由宿主选择保存 bundle
    Plugin-->>Host: 可回放结构化结果
```

## 功能层

| 层 | 主要职责 | 代码入口 | 依赖方向 |
|---|---|---|---|
| foundation | 语义对象和不可变契约 | `core.py`、`theory.py`、`framework/contracts.py` | 不依赖其他层 |
| kernel | 目标反推、路径选择、观察、验证、精简和回放 | `framework/engine.py`、`bindings.py`、`routes.py`、`retention.py` | foundation |
| reasoning | 反思、演化、关系、条件、前提和结构审查 | `framework/` 下的 `reasoning/`、`evaluation/`、`projection/`、`operations/` | kernel |
| lifecycle | Agent 状态、动态模块、权限、工具、轴质量和持久化 | `framework/agents/` 和 `framework/operations/` 内的激活、试用模块 | foundation、kernel |
| plugin | 宿主边界、模型适配和证据索引 | `framework/plugin.py`、`framework/providers/`、`framework/agents/evidence_index.py` | kernel、lifecycle |
| knowledge | CLIS 关系审阅、选轴与重规划、停止与追问、局部试算、行为验算与修订 | [graph.py](../../lantern/framework/knowledge/graph.py)、[planning.py](../../lantern/framework/knowledge/planning.py)、[stopping.py](../../lantern/framework/knowledge/stopping.py)、[questioning.py](../../lantern/framework/knowledge/questioning.py)、[replay.py](../../lantern/framework/knowledge/replay.py)、[projection.py](../../lantern/framework/knowledge/projection.py) | foundation、kernel、plugin、lifecycle |
| host | 进程和用户入口 | `cli.py`、`__main__.py`、包公开导出 | plugin、lifecycle |
| research | 早期发现 API、实验脚本、报告和数据 | `discrete/`、`studies/`、`examples/`、`data/` | foundation |

完整清单可以通过下面的命令查看。

```powershell
uv run python -m lantern architecture
```

Python 调用也可以读取同一份清单。

```python
from lantern import architecture_manifest

manifest = architecture_manifest()
```

## 核心模块职责

### Foundation

- `lantern.core` 保留早期通用轴、案例和空间对象
- `lantern.theory` 定义领域、字段、原则和模式
- `lantern.framework.contracts` 定义现代投影的 `Task`、`Observation`、`Limits`、`Result` 等契约

契约对象应保持不可变、可验证和可导出。它们不应读取环境变量，也不应执行网络或文件写入。

### Kernel

- `framework.bindings` 把原则、算子和规则绑定到领域
- `framework.engine` 执行一轮完整投影
- `framework.routes` 从目标反推观察和规则路径
- `framework.retention` 处理结果精简、摘要和可复算检查

Kernel 只接受显式的 facts、reader、proposer 和 limits。模型响应不能绕过 `Observation`、`Proposal`、规则验证和结果审计。

### Lifecycle

- `framework.agents.agent_contracts` 保存 Agent、模块、证据、结论和事件的公开形状
- `framework.agents.runtime` 把 Agent 状态机接到 Lantern 投影
- `framework.agents.dynamic_modules` 提供发现、审批、自动插拔、快照和卸载
- `framework.agents.axis_quality` 管理反馈、分层先验和轴资格门控
- `framework.agents.tool_runtime` 和 `tool_schema` 管理只读工具契约
- `framework.agents.state_store` 负责本地 bundle 的保存和恢复

模块状态改变时，运行时比较前后快照。投影结果会标记为 stale，宿主应重新投影。

### Plugin

- `PluginManifest` 描述插件身份、版本、能力和权限
- `ProjectionRequest` 描述主题、目标、轴、材料、限制和动态模块选择
- `ProjectionPlugin` 统一显式领域和 DSH 动态领域的执行入口
- `ProjectionPlugin.save_bundle()` 通过 `JsonStateStore` 保存宿主选择的运行状态
- `ProjectionResponse` 返回 `Result`、插件清单和运行 bundle
- `framework.providers.adapters` 约束文本 reader 和模型 proposer
- `framework.providers.agnes` 是可选的 Agnes provider
- `framework.agents.evidence_index` 支持跨任务证据索引

宿主可以传入 callable model，也可以传入带 `adapters(task, documents)` 的模型客户端。宿主可以在创建插件时绑定 `model_provider`，后续投影会复用宿主当前模型。Python 宿主可以附带已经验证的 `Rule`，JSON 进程宿主通过 DSH 模块提供规则。插件不绑定某一家模型。

Lantern 不会从本地进程自动探测 ChatGPT 或 Codex 当前会话模型。实时模型调用必须由宿主 Agent 注入，保证模型权限、上下文和审计仍由宿主控制。

## 公开 API 规范

首选入口保持在 `lantern` 包和 `lantern.framework` 包的公开导出中。

```python
from lantern import (
    Axis,
    DynamicModuleManager,
    Lantern,
    ProjectionPlugin,
    ProjectionRequest,
)
```

内部模块可以继续提供细粒度实现，但新宿主集成不应依赖以下内容。

- 以 `_` 开头的函数和类
- `framework.engine._Execution` 等内部执行对象
- 研究脚本中的实验常量
- 未经过 `Exportable` 或公开契约验证的字典

## 源码、实验和兼容入口

[目录与测试分组](../../lantern/README.md#代码目录)按功能组织。公开接口由 `lantern` 和 `lantern.framework` 提供。`lantern/architecture.py` 描述的是功能层，一个子包可以同时包含不同层的实现。例如 `operations/` 里的候选提议属于推理，试用与激活属于生命周期。

- 领域推理放在 `lantern/framework/` 的相应子包。可独立调用的有限表算法放在 `lantern/discrete/`。运行时不依赖实验记录或模型评测题。
- 新实验放入 [studies](../../lantern/studies/README.md)，用 `python -m lantern.studies.<模块>` 运行。独立演示使用 `lantern.examples`。协议、数据和结果各自存放，统一从 [paths.py](../../lantern/studies/paths.py) 取路径。
- 旧的库导入名由 [兼容表](../../lantern/_compat.py) 指向同一个模块对象。例如 `lantern.threshold` 可继续使用，新代码使用 `lantern.discrete.threshold`。原 `python -m lantern.<实验名>` 命令保留。统一使用新包路径引用实验脚本。
- `dsh/lantern-plugin.mjs` 只注册工具，`dsh/lib/` 随插件安装。`dsh/studies/` 和 `dsh/tests/` 仅用于仓库验收。测试用材料和评分参照不进入生产提示。
- 开发时从[文档导航](../README.md)选入口。文档迁移后更新相对链接和示例。为保持协议内容及其摘要不变，协议中既有的数据链接通过说明页指回原始数据清单。

## 文档规范

| 文档 | 读者 | 内容边界 |
|---|---|---|
| 根目录 `README.md` | 第一次使用者 | 理论摘要、CLI、模型配置和入口索引 |
| [docs/theory/FOUNDATIONS.md](../theory/FOUNDATIONS.md) | 理论读者 | 直觉、假说、命题证明、反例和可检验的边界 |
| `docs/design/ARCHITECTURE.md` | 开发者和宿主集成者 | 分层、数据流、模块边界和规范 |
| `docs/guides/PLUGIN.md` | 插件接入者 | `ProjectionPlugin` 的调用契约 |
| `lantern/README.md` | 框架使用者 | 理论到代码的完整接入指南 |
| `docs/guides/FRAMEWORK.md` | 领域扩展者 | 轴、规则、原则和领域编译 |
| `docs/guides/DSH_INTEGRATION.md` | 生命周期扩展者 | 动态模块、审批和自动插拔 |
| `dsh/lantern-plugin.mjs` | DeepSeek Harness 接入者 | 八个 Lantern 工具、当前 Agent 模型桥接和受控 Python 子进程 |
| `docs/design/AGENT_KNOWLEDGE_ARCHITECTURE.md` | 知识库设计者 | 证据、索引、派生关系和回放 |
| `docs/project/SYSTEM_AUDIT.md` | 维护者 | 审查证据、风险和迭代计划 |
| `docs/research/experiments/THEORY.md` 及实验文档 | 研究者 | 假设、实验和数据结果 |

新增文档应先确定读者和层级，再链接到这里。运行命令、公开类名和目录名必须与代码一致。

## 规范化计划

### 已完成

- 以 `ProjectionPlugin` 作为宿主边界
- 以 `DynamicModuleManager` 复用 DSH 生命周期
- 以 `EvidenceRecord`、`DerivedClaim` 和 `ProjectionRecord` 作为证据出口
- 以 `architecture_manifest()` 作为代码和文档共享的模块清单
- CLI 增加 `architecture` 命令
- 增加 JSON Lines stdio 适配器，提供九个 host operation
- 完成真实 Agnes、DSH 动态模块和本地规则的端到端验证

### 下一阶段

- 为 HTTP 或 MCP 适配器固定同一份请求和响应 schema
- 把跨任务证据持久化抽成宿主可替换的 `EvidenceStore`
- 为模块、轴和 provider 增加版本兼容检查
- 保留兼容性检查，新增命令使用分类后的路径

当前架构优先保证边界清楚、结果可回放和宿主可替换。跨进程适配器和分布式多 Agent 调度属于后续层，不改变核心投影契约。
