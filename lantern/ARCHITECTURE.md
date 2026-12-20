# Lantern 架构与模块规范

本文是代码目录、插件边界和文档入口的单一架构说明。理论讨论保留在专题文档中，代码职责以本文件和 `lantern.architecture.architecture_manifest()` 为准。

## 目标边界

Lantern 是宿主 Agent 内部的投影和证据内核。宿主 Agent 负责对话、任务分解、外部工具、身份权限和最终行动。Lantern 负责把一个主题转换成可观察的轴、可验证的规则、带来源的证据和可回放的结果。

## 总体架构

```mermaid
flowchart TB
    H[宿主 Agent\n对话 · 任务 · 工具 · 行动]
    C[Host Adapter\nPython · CLI · stdio/HTTP/MCP]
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

    H --> C
    C --> P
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

Lantern 的投影路径保持单向可审计。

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
| reasoning | 反思、演化、关系、条件、前提和结构审查 | `framework/reflection.py`、`evolution.py`、`conditions.py` 等 | kernel |
| lifecycle | Agent 状态、动态模块、权限、工具、轴质量和持久化 | `agent_contracts.py`、`runtime.py`、`dynamic_modules.py`、`axis_quality.py`、`state_store.py` | foundation、kernel |
| plugin | 宿主边界、模型适配和证据索引 | `plugin.py`、`adapters.py`、`agnes.py`、`evidence_index.py` | kernel、lifecycle |
| host | 进程和用户入口 | `cli.py`、`__main__.py`、包公开导出 | plugin、lifecycle |
| research | 早期发现 API、实验脚本、报告和数据 | 顶层兼容模块、`*_study.py`、`data/` | foundation |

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

- `framework.agent_contracts` 保存 Agent、模块、证据、结论和事件的公开形状
- `framework.runtime` 把 Agent 状态机接到 Lantern 投影
- `framework.dynamic_modules` 提供发现、审批、自动插拔、快照和卸载
- `framework.axis_quality` 管理反馈、分层先验和轴资格门控
- `framework.tool_runtime` 和 `tool_schema` 管理只读工具契约
- `framework.state_store` 负责本地 bundle 的保存和恢复

模块状态改变时，运行时比较前后快照。投影结果会标记为 stale，宿主应重新投影。

### Plugin

- `PluginManifest` 描述插件身份、版本、能力和权限
- `ProjectionRequest` 描述主题、目标、轴、材料、限制和动态模块选择
- `ProjectionPlugin` 统一显式领域和 DSH 动态领域的执行入口
- `ProjectionPlugin.save_bundle()` 通过 `JsonStateStore` 保存宿主选择的运行状态
- `ProjectionResponse` 返回 `Result`、插件清单和运行 bundle
- `framework.adapters` 约束文本 reader 和模型 proposer
- `framework.agnes` 是可选的 Agnes provider
- `framework.evidence_index` 支持跨任务证据索引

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

## 研究兼容层

顶层的 `discovery.py`、`selection.py`、`refinement.py`、`reader.py`、`adapter.py` 和多个 `*_study.py` 文件来自早期研究路径。它们仍用于兼容 API、实验和测试，暂时不移动目录。

后续迁移遵循下面的规则。

1. 新的 Agent 集成只使用 `ProjectionPlugin` 和 `framework` 公开契约
2. 新的实验放入 `*_study.py` 或独立研究包，不反向导入 host 层
3. 已验证的研究能力先提炼为 `framework` 契约和测试，再进入默认运行路径
4. 兼容层迁移完成后，再考虑目录移动和旧 API 的弃用周期

## 文档规范

| 文档 | 读者 | 内容边界 |
|---|---|---|
| 根目录 `README.md` | 第一次使用者 | 理论摘要、CLI、模型配置和入口索引 |
| `lantern/ARCHITECTURE.md` | 开发者和宿主集成者 | 分层、数据流、模块边界和规范 |
| `lantern/PLUGIN.md` | 插件接入者 | `ProjectionPlugin` 的调用契约 |
| `lantern/README.md` | 框架使用者 | 理论到代码的完整接入指南 |
| `lantern/FRAMEWORK.md` | 领域扩展者 | 轴、规则、原则和领域编译 |
| `lantern/DSH_INTEGRATION.md` | 生命周期扩展者 | 动态模块、审批和自动插拔 |
| `dsh/lantern-plugin.mjs` | DeepSeek Harness 接入者 | `lantern_project` 工具、当前 Agent 模型桥接和受控 Python 子进程 |
| `lantern/AGENT_KNOWLEDGE_ARCHITECTURE.md` | 知识库设计者 | 证据、索引、派生关系和回放 |
| `lantern/SYSTEM_AUDIT.md` | 维护者 | 审查证据、风险和迭代计划 |
| `lantern/THEORY.md` 及实验文档 | 研究者 | 假设、实验和数据结果 |

新增文档应先确定读者和层级，再链接到这里。运行命令、公开类名和目录名必须与代码一致。

## 规范化计划

### 已完成

- 以 `ProjectionPlugin` 作为宿主边界
- 以 `DynamicModuleManager` 复用 DSH 生命周期
- 以 `EvidenceRecord`、`DerivedClaim` 和 `ProjectionRecord` 作为证据出口
- 以 `architecture_manifest()` 作为代码和文档共享的模块清单
- CLI 增加 `architecture` 命令
- 增加 JSON Lines stdio 适配器，提供 `describe` 和 `project` 操作
- 完成真实 Agnes、DSH 动态模块和本地规则的端到端验证

### 下一阶段

- 为 HTTP 或 MCP 适配器固定同一份请求和响应 schema
- 把跨任务证据持久化抽成宿主可替换的 `EvidenceStore`
- 为模块、轴和 provider 增加版本兼容检查
- 完成研究兼容层的迁移清单和弃用策略

当前架构优先保证边界清楚、结果可回放和宿主可替换。跨进程适配器和分布式多 Agent 调度属于后续层，不改变核心投影契约。
