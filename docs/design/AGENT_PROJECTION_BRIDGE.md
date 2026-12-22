# Agent 投影桥

这份文档把灯笼框架、通用 Agent 和 DSH 动态能力放到同一条可执行路径中。核心问题是怎样让 Agent 选择一组维度、在能力可用的前提下完成一次投影，并且在运行期间发现骨架变化时拒绝把旧快照继续当成最新依据。

## 一、三层分工

| 层 | 负责内容 | 不负责的内容 |
|---|---|---|
| `AgentRuntime` | 任务状态、权限、行动、阶段转换和事件记录 | 直接改写领域规则或轴定义 |
| `DynamicModuleManager` | 能力发现、依赖、按需唤醒、休眠、卸载和热替换，提供轴和规则 | 决定正式答案 |
| `Lantern` | 轴、规则、观察、投影、交叉核查和结果 | 管理 Agent 工具生命周期 |

这三层组合后，灯笼的“点亮”不再是一次没有边界的模型调用，而是一笔有版本的推理事务。Agent 负责事务边界，DSH 负责能力供给，Lantern 负责事务内部的证据推理。

## 二、一次投影的执行顺序

```text
任务
  ↓
选择能力或轴
  ↓
按需唤醒模块
  ↓
冻结 DynamicModuleSnapshot
  ↓
编译不可变 Lantern 领域
  ↓
观察 → 投影 → 交叉 → 核查
  ↓
比较投影前后的能力快照
  ├─ 未变化 → 写入 projection_completed，进入 verify / revise / ask_user
  └─ 已变化 → 写入 stale 结果，进入 pause，等待重新投影
```

模块在快照建立之前可以被唤醒。快照建立之后，领域对象不会因为后续插拔而被修改。读取器或回调如果在投影期间改变模块集合，当前结果仍可作为观测记录保留，但不能直接作为最新能力下的正式结论。

## 三、为什么必须有 `stale`

投影结果依赖两个版本。一个是 Lantern 领域版本，另一个是动态能力快照版本。只记录答案而不记录这两个版本，会把“在旧轴集合上得到的正确结果”误认为“在当前轴集合上仍然有效”。

因此 `AgentRuntime.project()` 把以下信息写入公开事件。

- `domain_version`，用于确认轴和规则的领域版本
- `module_generation`、`axis_generation` 和 `rule_generation`，用于确认当前动态快照代次
- `initial_module_generation`、`initial_axis_generation` 和 `initial_rule_generation`，用于回放能力是否在本轮发生变化
- `answers`、`missing` 和 `needs`，用于继续追问或复核
- `projection_spent`，用于和 Agent 工具预算分开核算
- `stale`，用于阻止旧快照继续向行动阶段流动

这里的 `stale` 是状态边界，不是对答案内容的否定。它只说明重新投影是必要的。

## 四、与灯笼多维投影思想的对应

1. 横向领域由能力包和轴所属模块提供。Agent 先按任务语义缩小领域范围。
2. 纵向问题由 `Axis` 提供。一次投影只使用被选中的轴集合，避免把所有维度无差别展开。
3. 轴之间的交叉由 Lantern 已登记的 `Rule` 和 `Principle` 完成。新维度必须能落到可验证的轴或规则上。动态知识包提供的规则经过 `DynamicRuleCatalog` 登记后才会进入领域快照。
4. 二次投影以一次结果的缺口、冲突或待确认项作为下一轮任务输入。它不会把模型的自由联想直接写回知识库。
5. 反馈只在投影结束后更新质量和路由。运行中的反馈不能改变本轮快照，否则同一结果无法回放。

## 五、通用 Agent 的后续接口边界

当前桥已经覆盖单 Agent 的只读投影。要继续接近 Codex、WorkBuddy 或 Claude 一类通用 Agent，应按以下顺序扩展。

1. 为工具和轴补充来源范围和兼容版本检查。工具输入输出的基础 schema 校验已经由 `tool_schema.py` 接入执行边界。
2. 将 `JsonStateStore` 接入 `export_bundle()` 和 `restore_bundle()` 统一入口，使 Agent 重启后能够重新建立同一能力边界。
3. 已将审批决定与模块来源、成本和风险字段绑定，并把审批记录纳入统一 bundle 恢复校验。下一步接入外部身份验证和授权策略。
4. 让能力包可以声明经过登记的规则和验证器，并在编译领域时一起形成不可变快照。
5. 在同一快照上运行多个轴 Agent。合并器只接收带来源、版本和核查状态的结果，再做去重、冲突分析和二次投影。
6. 在固定数据集和真实任务上测量轴覆盖、读取成本、核查成本、过期率和用户反馈，最后再调整轴评分或休眠策略。

## 六、当前实现位置

- 运行时入口是 `lantern/framework/agents/runtime.py` 的 `AgentRuntime.project()`，`lantern/framework/agent.py` 保留兼容导入。
- Agnes 的真实模型请求已经通过 `lantern.agnes check` 接入该投影入口，模型只负责观察和规则提议，结果仍由本地 Lantern 规则验证。
- `projection_completed` 事件携带 `ProjectionRecord`，记录公开核查轮次、版本代次和结果指纹，不保存原文引文或模型响应。
- `save_bundle()` 和 `restore_stored_bundle()` 通过 `JsonStateStore` 保存与恢复 Agent 和模块的统一状态边界。
- `DynamicModuleManager(require_approval=True)` 可在 `stage` 阶段阻止未经明确批准的模块自动激活。
- `DynamicModuleSpec.source/cost/risk` 与 `approval_policy` 可按模块边界自动要求复核，策略本身不能替代 `approve()` 的明确授权。
- `approval_authorizer` 可在 `approve()` 前校验主体和原始凭据，拒绝决定会保留为公开事件。
- `export_state()` 会公开记录审批状态、主体、凭据摘要、理由、来源、成本和风险，`restore_state()` 会拒绝被篡改的审批记录。
- `unplug_async()`、`sleep_async()` 和 `quarantine_async()` 会等待异步 disposer 完成后再撤销贡献。
- 工具 schema 入口是 `lantern/framework/agents/tool_schema.py`，只允许确定性的 JSON-like 校验规则。
- 轴选择支持 `DynamicModuleManager.ensure_axis()`，能力选择支持 `ensure_capability()`。
- 领域快照由 `DynamicModuleManager.compile_lantern()` 生成，并带有模块、轴和规则代数。
- 测试位于 `lantern/tests/agents/test_agent.py`，覆盖正常投影和投影期间模块变化导致的暂停。

当前实现仍然只允许只读工具、轴和规则贡献。Agent 状态和动态模块生命周期都支持 JSON 导出与严格回读，`export_bundle()` 和 `restore_bundle()` 提供统一恢复边界，`JsonStateStore` 提供原子落盘和摘要校验。模块恢复要求同版本候选已重新发现并重新走生命周期，文件写入、终端修改、外部消息发送和多 Agent 合并都保留在后续阶段。
