# 通用 Agent 主线架构与开发路线

## 一、目标

以灯笼框架为推理内核，构建一个能够理解任务、检索知识、调用工具、修改工作区、复核结果、持续记忆并与人协作的通用 Agent。目标能力覆盖 Codex、WorkBuddy、Claude 一类系统的共同基础，同时保留灯笼框架的证据、版本、来源、预算和回退约束。

通用 Agent 的核心不只是模型调用，而是一个可回放的任务运行系统。

```text
用户目标
  ↓
任务理解与约束提取
  ↓
灯笼轴选择与计划
  ↓
知识检索、工具调用、多 Agent 协作
  ↓
结果核查、冲突处理、权限检查
  ↓
工作区变更或结构化回答
  ↓
记忆、反馈和轴质量更新
```

## 二、分层架构

### 1. 模型适配层

负责对接不同模型和服务商，统一文本、结构化输出、工具调用、流式响应、重试、超时和 token 统计。模型只生成候选计划、候选轴、工具参数和解释，不能直接绕过运行时修改正式状态。

### 2. 灯笼推理内核

复用当前的 `Lantern`、`Rule`、`Principle`、`RelationAxis`、条件树、复查预算和会话机制，负责以下工作。

- 从任务反推出需要的知识和观察
- 选择横向领域与纵向角度
- 执行一次投影和关系之间的二次投影
- 保存推导、证据、来源、版本和不确定性
- 在冲突、未知、超限和搜索未完成时停止或回退

### 3. Agent 运行时

运行时负责把推理计划变成有边界的行动。

```text
AgentState
  task
  workspace
  observations
  working_memory
  pending_actions
  tool_results
  approvals
  budget
  audit_log
```

运行时循环采用有限状态机，而不是无限自我对话。

```text
understand → plan → authorize → act → observe → verify →
  accept / revise / ask_user / pause / fail
```

每一轮都要有停止条件、剩余预算和下一步理由。工具调用失败、结果冲突或权限变化时回到计划阶段，保留失败记录。

### 4. 工具与工作区层

工具必须通过统一契约注册。每个工具声明输入结构、输出结构、权限范围、是否有副作用、预计成本、可回滚性和超时策略。

```text
ToolSpec
  id
  version
  input_schema
  output_schema
  permissions
  side_effects
  cost
  timeout
  reversible
```

文件、终端、Git、搜索、浏览器、数据库和外部 API 都属于工具。工具结果进入证据链，工具本身不能修改轴评分、正式答案或长期记忆。

### 5. 记忆层

记忆分成四种，保存期限和可信程度不同。

- 工作记忆，当前任务的上下文、计划、工具结果和待处理冲突
- 情节记忆，某次任务的输入、行动、结果、失败和用户反馈
- 语义记忆，经过验证的知识点、关系、规则和来源
- 程序记忆，经过验证的工具流程、脚本和操作模板

每条记忆都要带有来源、版本、适用范围、验证状态和最后使用时间。沉睡记忆保留在库中，任务路由命中时再唤醒。材料版本改变或证据冲突时，相关记忆进入待复核状态。

### 6. 轴库与多 Agent 层

轴库提供领域标签、抽象角度、规则、成本和质量统计。调度器根据任务选择互补轴，把不同轴分配给不同 Agent。每个 Agent 返回统一的 `ProjectionResult`，合并器负责去重、来源检查、冲突分析和二次投影。

多 Agent 的并行边界应以证据和工具边界为依据。共享同一来源的结果只能形成一致性检查，不能被计为独立证据。

### 7. 交互与审批层

用户需要能看到当前任务、计划、将要调用的工具、读取和写入范围、剩余预算、冲突和暂停原因。高风险或不可逆操作需要明确审批。低风险、可回滚、已授权的操作可以按策略自动执行。

### 8. 评估与反馈层

评估区分答案正确性、任务完成度、证据完整度、工具成功率、成本、用户有效性和安全事件。用户的“好用”反馈与独立事实核查分开记录。轴质量、工具可靠性和记忆可信度分别更新。

## 三、与现有代码的对应关系

| 通用 Agent 模块 | 当前基础 | 需要补充 |
|---|---|---|
| 任务理解 | `Task`、`Reflection`、`FollowUp` | 任务意图、约束和风险结构化提取 |
| 推理内核 | `Lantern`、`Rule`、`Principle`、`AgentRuntime.project()` | 统一投影事件和跨模块结果合并 |
| 会话状态 | `InquirySession`、`Memory`、`AgentState` | 通用 Agent 状态和任务恢复 |
| 轴库 | `Axis`、`Operator`、条件树、关系轴 | `AxisSpec`、版本指纹、质量生命周期 |
| 工具适配 | `adapters.py`、`agnes.py`、`framework/agents/tool_runtime.py`、`framework/agents/runtime.py` | 写工具、权限、执行器、回滚 |
| 复查和预算 | `ReviewBatch`、`plan_conditions` | 多资源预算和行动预算 |
| 证据审计 | `Review`、`GoalAudit`、`PremiseReport` | 工具结果、文件变更和外部响应的来源链 |
| 多 Agent | 候选提议接口 | 调度器、结果合并器和冲突仲裁 |
| 人类反馈 | 复查和验证材料 | 轴评分、记忆评分和工具评分 |

## 四、最小可用 Agent

第一版不追求覆盖所有工具，先建立可回放的单 Agent 闭环。

### 必须支持

1. 接收一个带目标、约束和工作区的任务
2. 从轴库选择有限的推理路径
3. 读取文件和执行只读命令
4. 返回工具调用计划和理由
5. 经过核查后提出文件修改或结构化答案
6. 对修改生成差异、测试结果和回滚信息
7. 保存任务记忆和用户反馈
8. 在预算耗尽、冲突、权限不足或结果不确定时暂停

### 暂不纳入第一版

- 自主发送外部消息
- 不可逆的系统操作
- 自动安装依赖和任意网络访问
- 无证据的长期事实写入
- 让多个 Agent 直接互相覆盖工作区

## 五、行动协议

所有行动先进入计划，再进入执行。

```text
ActionProposal
  id
  task_id
  tool_id
  arguments
  expected_effect
  required_permissions
  evidence_basis
  estimated_cost
  rollback_plan
```

执行后返回。

```text
ActionResult
  action_id
  status
  output
  evidence_refs
  changed_resources
  actual_cost
  reversible
  error
```

正式答案只使用已经核查的 `ActionResult`。工具输出中的模型建议、未验证文件内容和用户未确认的假设都保持为候选状态。

## 六、开发阶段

### 阶段 A  运行时契约

`framework/agents/agent_contracts.py`、`tool_runtime.py`、`dynamic_modules.py` 和 `runtime.py` 共同提供 `AgentState`、`AgentTask`、`ToolSpec`、`ActionProposal`、`ActionResult`、`AgentEvent`、`ReadOnlyToolRegistry` 和 `AgentRuntime`。`framework/agent.py` 保留兼容导入。当前实现只允许只读工具，具备权限检查、预算检查、工具版本检查、失败封装和相同调用的确定性回放。`AgentRuntime.project()` 已把动态能力唤醒、轴快照编译、Lantern 投影和 Agent 事件流接成一条路径。验收标准是同一输入、同一工具结果和同一轴版本能够得到相同状态轨迹，投影期间的能力变化必须被标记为过期。

投影桥遵循一条固定边界。Agent 负责任务状态和能力生命周期，动态模块负责提供轴、规则与工具，Lantern 负责在不可变快照上完成投影。模块在投影开始前可以被唤醒，投影开始后快照冻结。运行中若模块集合、轴集合、规则集合或能力代次发生变化，结果可以保留为观测记录，但 Agent 必须暂停并要求重新投影。

### 阶段 B  轴库和任务路由

新增 `AxisSpec`、领域标签、观察角度、适用条件、版本指纹和质量状态。实现两级检索和精确绑定，禁止仅凭语义相似直接执行未登记轴。

### 阶段 C  工作区执行

接入文件读取、目录浏览、只读终端、差异生成和测试执行。所有写入先生成补丁或行动计划，审批通过后才执行。失败时保留状态和回滚信息。

### 阶段 D  记忆和恢复

把 `InquirySession` 的沉睡与唤醒扩展到任务记忆。实现任务中断、恢复、材料版本变化和记忆失效。长期记忆写入需要来源和验证状态。

### 阶段 E  多 Agent 协同

先实现同一进程内的并行轴执行和确定性合并。加入来源重叠、循环依赖、冲突仲裁和共享预算检查，再考虑跨进程或跨机器协同。

### 阶段 F  模型和真实任务评估

固定训练、校准、验证和测试材料。比较单 Agent、轴选择、工具执行和多 Agent 策略。模型只负责候选生成、提取和排序，正式答案仍由证据核查决定。

## 七、第一阶段的具体任务

下一轮建议继续补齐阶段 A 的审批和来源边界。

1. 接入外部身份验证和授权策略，并让恢复后的模块默认重新审批
2. 在固定数据集上比较静态轴库、按需插拔和休眠唤醒三种路由成本
3. 在固定数据集上比较静态轴库、按需插拔和休眠唤醒三种路由成本
4. 将真实模型请求纳入固定评估矩阵，记录引文通过率、回退和 token 成本
5. 保持现有 `Lantern.run`、`ReviewBatch.plan` 和条件精简接口不变

阶段 A 的运行时骨架、输入 schema、状态回读、投影桥、原子状态存储、Agent 与模块 bundle 恢复、动态模块事件完整性、公开投影回放记录、统一状态存储入口、基础用户审批边界、来源成本风险策略、bundle 审批审计和异步 disposer 已经具备。Agnes 已通过 `AgentRuntime.project()` 完成最小真实模型接入，外部身份验证、文件写入和 Git 操作仍待接入，随后再接入多 Agent 调度和固定数据集评估。

## 八、DSH 自动插拔接入

DSH 作为动态能力的控制层接入。审查的源码位于 `D:\dsh\tools\dsh-source-0.2.2-rc.5`。Cordis 的 fiber、effect、依赖注入和 HMR 恢复语义已经映射到 `lantern/framework/agents/dynamic_modules.py` 的 `DynamicModuleManager`。详细映射见 [`DSH_INTEGRATION.md`](../guides/DSH_INTEGRATION.md)。

### 动态能力的生命周期

```text
discovered → staged → plugged → active
                              ↓
                         dormant / quarantined
                              ↓
                         unplugged / retired
```

- `discovered` 发现模块清单和版本
- `staged` 检查依赖、权限、来源和兼容性
- `plugged` 把模块登记到当前 Agent 上下文
- `active` 允许任务路由和投影选择使用
- `dormant` 保留模块和状态，当前问题暂时不调用
- `quarantined` 发生冲突、失败或质量下降，停止自动选择
- `unplugged` 从当前运行上下文移除，历史结果仍可回放
- `retired` 默认检索不再返回，保留审计记录

### 自动插拔规则

1. 任务缺口只能触发候选模块发现，不能直接启用未登记模块。
2. 插入前检查模块身份、版本、依赖、权限、成本和质量状态。
3. 当前行动执行期间冻结能力快照。插拔操作在行动完成或安全暂停点提交。
4. 卸载模块时，依赖它的待执行行动全部标记为 `stale`，不继续使用旧能力。
5. 模块状态改变必须产生 `AgentEvent`，包含模块版本、触发原因和受影响行动。
6. 失败模块进入隔离状态，恢复需要新的验证或人类批准。
7. 休眠和卸载不等同于删除。模块历史、证据和质量记录继续保留。

### 与灯笼轴库的关系

DSH 插拔的是可执行能力包。能力包可以包含一个或多个领域轴、工具适配器、记忆读写器或验证器。灯笼轴库仍负责投影选择、证据核查和结果合并。DSH 负责能力的发现、加载、休眠、隔离和卸载。

```text
DSH 发现与装载
        ↓
灯笼轴库登记与版本校验
        ↓
任务路由选择投影轴
        ↓
Agent 执行和核查
        ↓
反馈更新质量，触发休眠、隔离或卸载
```

### 已实现的第一版

- `DynamicModuleSpec` 声明模块版本、依赖、能力、权限、只读工具以及来源、成本和风险
- `DynamicModuleManager` 提供 discover、plug、ensure_tool、unplug、sleep、quarantine、recover 和 reload
- `DynamicAxisCatalog` 让模块拥有的灯笼轴随模块一起登记、休眠和撤销
- `DynamicRuleCatalog` 让模块拥有的 Lantern 规则随模块一起登记、休眠和撤销
- `DynamicModuleManager.ensure_axis()` 允许投影按选中的轴自动唤醒对应模块
- `DynamicModuleManager.compile_lantern()` 将当前活跃轴和规则编译为带代数版本的不可变 Lantern 领域快照
- `AgentRuntime.project()` 将能力唤醒、领域快照、Lantern 运行和过期检测接成一个 Agent 事务
- `pending` 模块在依赖恢复后自动唤醒，依赖方在提供方卸载时先挂起
- 工具注册拥有 owner 和 binding generation，待执行行动发现代次改变会停止
- 模块事件进入 Agent 事件流，清理回调失败也会留下可回放诊断
- 热替换激活失败时恢复旧版本

第一版只允许只读能力热插拔。文件写入、终端修改和外部消息仍需显式审批。

### 下一步实现

1. 接入外部身份验证和授权策略，并让恢复后的模块默认重新审批。
2. 在固定数据集上比较静态轴库、按需插拔和休眠唤醒三种路由成本。
