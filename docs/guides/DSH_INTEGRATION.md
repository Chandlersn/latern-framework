# DSH 自动插拔与 Lantern Agent

## 0. 可直接加载的实时模型插件

仓库中的 `dsh/` 目录现在提供一个可链接到 DeepSeek Harness 的 bundle。它注册八个 Lantern 工具。
其中 `lantern_project` 通过 DSH 的实时模型服务完成 Lantern 的 `observe` 和 `propose` 调用，
其余工具在受控 Python host 中执行确定性分析。

```text
dsh/
├── package.json
├── cordis.patch.yml
├── lantern-plugin.mjs
├── lib/
│   ├── guidance.mjs
│   ├── tools.mjs
│   └── bridge.mjs
└── profile.patch.yml
```

入口文件负责注册。系统提示在 [guidance.mjs](../../dsh/lib/guidance.mjs)，八个操作及参数在 [tools.mjs](../../dsh/lib/tools.mjs)，模型选择与 Python 子进程通信在 [bridge.mjs](../../dsh/lib/bridge.mjs)。安装时需要保留整个 `lib/`。可以使用 `profile.patch.yml` 直接挂载本地插件完成验证。

在源码根目录启动尚未安装此 bundle 的 headless profile 时，显式传入 Python 工作目录和解释器。

```powershell
$env:LANTERN_ROOT = (Resolve-Path .).Path
$env:LANTERN_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
dsh --profile headless --patch ./dsh/profile.patch.yml "调用 lantern_architecture 查询 foundation 层"
```

也可以在 DSH 插件管理器中安装仓库下的 `dsh/` 目录。安装入口是 `cordis.patch.yml`。
从快捷方式启动 Web 宿主时，可在[本机 profile](../../dsh/README.md#固定一个-web-profile-的配置)中设置这两个路径，让不同目录的子代理复用同一配置。

### 实时模型调用路径

```text
DSH Agent 当前 model.current()
        │  tool:lantern 系统提示引导宿主从当前问题拟定 axes 和 goals
        │
        ▼
lantern_project 工具
        │  ctx.llm.stream(provider, model, messages)
        ▼
DSH 当前模型输出结构化 observe/propose JSON
        │
        ▼
Python lantern.plugin_host --provider host
        │  Lantern ProjectionPlugin / AgentRuntime / 本地 verify
        ▼
证据、DerivedClaim、ProjectionResponse
```

主会话先按[问题生成观察轴](../../dsh/README.md#从用户问题生成第一批轴)，检查整组读数能否区分可能的相反判断。这一步沿用宿主已有的工具决策，不增加模型桥接操作。进入工具后，`observe` 只摘录当前问题的证据，`propose` 只处理已登记的候选规则。初始选轴提示不会重复注入两者。逐轴读取会单独提示核对来源、记录和字段。[首轮选轴对照](../research/axes/AXIS_PROMPT_STUDY.md)记录了同一文件引错行仍能通过字面校验的边界。[离线复核](../research/axes/AXIS_SELECTION.md)分别检查漏问、重复提问和引文归属。

工具与 host operation 的对应关系如下。

| DSH 工具 | host operation | 模型调用 |
| --- | --- | --- |
| `lantern_project` | `project` | 是 |
| `lantern_architecture` | `architecture` | 否 |
| `lantern_evidence` | `evidence` | 否 |
| `lantern_distill` | `distill` | 否 |
| `lantern_axis_quality` | `axis_quality` | 否 |
| `lantern_relations` | `relations` | 否 |
| `lantern_conditions` | `conditions` | 否 |
| `lantern_review_operation` | `review_operation` | 否 |

插件不会读取 ChatGPT、Codex 或 DeepSeek 的密钥，也不会自行创建第二套模型客户端。`agent.model.current()` 提供的 `provider`、`model` 和可选 `reasoningEffort` 原样交给 `ctx.llm.stream()`。如果当前 Agent 没有模型选择，可以在插件配置中设置 `provider` 和 `model`。

模型调用发生在 DSH 当前会话权限内。Python 子进程只接收结构化的 Lantern 请求，不能访问 DSH 的模型凭据。DSH 通过 `subprocess` 服务负责子进程取消和清理。

### 最小验证输入

让 DSH Agent 调用 `lantern_project`，传入下面的对象。

```json
{
  "subject": "release-status",
  "goals": ["status"],
  "axes": [{"key": "status", "question": "what is the release status"}],
  "documents": {"release-note": "The release status is ready."}
}
```

JSON 工具边界不接收可执行 Python `Rule`。这条边界保留了宿主插件的安全性。需要动态规则时，使用已审核的 DSH 模块，再通过 Python `ProjectionPlugin(modules=...)` 接入规则目录。

## 1. 源码审查结论

本轮审查的 DSH 源码位于 `D:\dsh\tools\dsh-source-0.2.2-rc.5`。项目的正式名称是 DeepSeek Harness，底层插件运行时是 Cordis。

与 Lantern 运行时最相关的实现位置如下。

| DSH 位置 | 观察到的机制 |
| --- | --- |
| `vendor/cordis/src/fiber.ts` | Fiber 状态、插件依赖、effect 收集、异步 disposer 和卸载等待 |
| `vendor/cordis/src/registry.ts` | 插件注册、fiber 创建、运行时查找和按插件删除 |
| `vendor/loader/src/index.ts` | 配置条目与 fiber 的绑定、依赖变化后的等待和重新激活 |
| `packages/boot/hmr/src/index.ts` | 模块变更检测、替换激活、旧实现删除和失败恢复 |
| `packages/boot/plugin-manager/README.zh.md` | profile 插件的启停、组合包安装、失败保留和 HMR 限制 |

DSH 的自动插拔并非简单地把模块从列表中删除。它会保存配置和运行时身份，在所需服务暂时不可用时进入 `PENDING`，服务恢复后重新加载。插件注册和事件监听都是所属 fiber 的 effect，fiber 卸载时自动撤销。热替换先尝试新实现，失败时恢复旧实现或保留清晰的失败状态。

## 2. Lantern 的映射

| DSH 概念 | Lantern 实现 |
| --- | --- |
| plugin runtime / fiber | `DynamicModuleManager` 的模块条目 |
| `inject` 依赖 | `DynamicModuleSpec.requires` |
| service 提供能力 | `DynamicModuleSpec.provides` |
| 工具注册表 effect | `ReadOnlyToolRegistry.register(..., owner=module_id)` |
| Lantern 规则注册 | `DynamicRuleCatalog.register(..., owner=module_id)` |
| disposer | `DynamicModuleManager` 的 `cleanup` 回调和 owner 校验卸载 |
| PENDING | `pending` 状态和依赖恢复后的唤醒 |
| ACTIVE | `active` 状态与可用工具绑定 |
| `fiber.dispose()` | `unplug()`、`sleep()` 或依赖级联挂起 |
| HMR replacement | `reload()` 的新版本激活和旧版本恢复事务 |
| plugin manager 诊断 | `ModuleEvent`、`DynamicModuleInfo` 和 `DynamicModuleSnapshot` |

```text
discovered → staged → plugged → loading → active
      ↑                                  ↓
      └──── pending ← dormant / unplugged
                         ↓
                  unloading → unplugged

失败加载 → failed → recover → discovered
质量或权限问题 → quarantined → recover
```

## 3. 已落地的运行时契约

`lantern/framework/agents/dynamic_modules.py` 现在提供动态模块和目录对象，`lantern/framework/agent.py` 保留兼容门面。

- `DynamicModuleSpec` 声明版本、依赖、能力、权限、只读工具、轴贡献、规则贡献和自动插入策略
- `DynamicModuleSpec.source`、`cost` 和 `risk` 为审批策略提供可审计的模块边界
- `DynamicModuleManager.discover()` 登记候选模块，不立即执行模块代码
- `DynamicModuleManager(require_approval=True)` 让候选模块在显式 `approve()` 前保持 `pending`
- `approval_policy` 可根据来源、成本和风险决定是否进入审批等待
- `approval_authorizer` 可在显式 `approve()` 前验证审批主体和凭据
- `plug()` 自动加载依赖，缺依赖时保留 `pending`
- `ensure_tool()` 在 Agent 提案引用未知工具时按需唤醒能够提供该工具的模块
- `ensure_axis()` 在投影选择某根轴时按需唤醒能够提供该轴的模块
- `unplug()` 先挂起依赖方，再撤销工具绑定并运行清理回调
- `sleep()` 保留模块记录和历史，暂时停止当前贡献
- `quarantine()` 阻止自动选择，`recover()` 通过新的加载尝试恢复
- `reload()` 以事务方式替换版本，激活失败时恢复旧实现
- `ModuleEvent` 记录模块版本、状态、原因和能力代次
- `DynamicModuleSnapshot` 提供当前活跃能力、轴和规则集合及其代次
- `DynamicAxisCatalog` 让模块拥有的轴随模块一起登记和撤销
- `DynamicRuleCatalog` 让模块拥有的 Lantern 规则随模块一起登记和撤销
- `compile_lantern()` 把当前活跃轴和规则编译成带代数版本的不可变 Lantern 领域快照
- `export_state()` 只导出模块生命周期、版本、请求状态和隔离原因，不导出处理器或可执行规则
- `restore_state()` 要求同版本模块已重新发现，并通过正常生命周期重新校验后才恢复活动状态
- `restore_state()` 校验模块事件序号、代次单调性、生命周期前后状态和热替换版本边界
- `approve()` 通过明确调用授予激活资格，`revoke_approval()` 先撤销贡献再进入隔离状态
- `export_state()` 记录审批状态、主体、凭据摘要、理由、来源、成本和风险，`restore_state()` 重新校验这些字段
- `unplug_async()`、`sleep_async()` 和 `quarantine_async()` 在异步 disposer 完成后再撤销贡献
- `JsonStateStore` 以原子替换和 SHA-256 摘要保存公开状态，检测文件损坏后拒绝回读
- `AgentRuntime.export_bundle()` 与 `restore_bundle()` 把 Agent 状态和动态模块状态作为一个恢复单元校验
- `AgentRuntime.project()` 在能力唤醒后编译领域快照并运行一次投影，把状态和结果写入 Agent 事件流
- `ProjectionRecord` 保存投影的公开核查轮次、版本代次和结果指纹，便于恢复后审计与离线回放
- `AgentRuntime.save_bundle()` 和 `restore_stored_bundle()` 通过 `JsonStateStore` 保存与恢复统一运行时 bundle
- 投影开始后比较动态模块快照，运行中发生插拔、休眠或热替换时把结果标记为 `stale` 并暂停 Agent

工具注册表为每个工具维护 binding generation。Agent 在提案阶段冻结工具代次，执行前发现代次变化会返回 `capability_snapshot_stale` 或 `capability_unavailable`。这对应 DSH 在执行边界上避免继续使用已卸载 fiber 的约束。

最小接入路径如下。

```python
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
runtime = AgentRuntime(task, registry, permissions=("workspace.read",), modules=modules)
```

Agent 第一次提出 `time.read` 时，模块才会被插入。调用 `modules.sleep("time-module")` 会撤销轴、规则和工具，后续提案再次命中时会重新唤醒模块。调用 `modules.compile_lantern(version="knowledge")` 会得到当前活跃轴和规则的领域快照。模块后续变化不会修改已经编译的领域对象。使用 `runtime.project(Task(...), capabilities=("time",))` 时，运行时会先唤醒能力，再冻结轴快照并完成一次 Lantern 投影。若读取器在投影中触发模块变化，结果事件会带有 `stale=True`，Agent 进入 `pause`。

## 4. 当前安全边界

本轮只允许动态模块贡献只读工具和轴定义。模块不能通过这个接口直接写工作区、修改正式答案、改变轴评分或写入长期记忆。写工具仍然需要后续的审批和回滚协议。

模块清理失败会保留 `cleanup_failed` 事件，并且先撤销已经登记的工具。这样可以避免清理失败把半卸载模块重新暴露给 Agent。

模块事件会进入 Agent 的公共事件流。模块自身的处理器、清理函数和原始异常不会进入导出数据。

## 5. 后续迭代

1. 接入外部身份验证和授权策略，并让恢复后的模块默认重新审批。
2. 在固定数据集上比较静态轴库、按需插拔和休眠唤醒三种路由成本。

验收重点是模块变化能够被观察、回放和拒绝。自动插入不能绕过权限，自动卸载不能留下旧工具，依赖恢复必须能够唤醒原本处于 `pending` 的能力。
