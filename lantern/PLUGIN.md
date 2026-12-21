# Lantern Projection Plugin

Lantern 可以作为投影插件装载到已有的通用 Agent。宿主 Agent 继续负责对话、任务分解、工具执行、模型选择和最终行动。Lantern 负责多轴投影、证据记录、结论核查、运行轨迹和可回放状态。

## 集成边界

```text
宿主 Agent
  ├─ 提供任务、材料、模型和权限
  ├─ 调用 ProjectionPlugin.project()
  └─ 根据结构化结果决定后续行动

Lantern 插件
  ├─ 组织投影轴和规则
  ├─ 通过模型或宿主 reader 获取观察
  ├─ 生成 EvidenceRecord 和 DerivedClaim
  ├─ 让 AgentRuntime 执行验证
  └─ 返回结果和可回放 bundle
```

插件不会直接执行宿主 Agent 的业务工具，也不会把模型输出直接写入长期记忆。宿主可以根据自己的权限策略保存 `bundle`，或者把其中的证据和结论写入自己的知识库。

## Python 接入

```python
from lantern import Axis, ProjectionPlugin, ProjectionRequest

request = ProjectionRequest(
    subject="proposal",
    goals=("status",),
    axes=(Axis("status", "what is the project status"),),
    documents={"source": "The project status is ready."},
)

# host_model 是宿主 Agent 提供的结构化模型调用函数
response = ProjectionPlugin().project(request, model=host_model)
print(response.status)
print(response.result.answers)
print(response.bundle)
```

宿主也可以在插件创建时绑定当前模型。后续投影会自动复用这个 provider。

```python
plugin = ProjectionPlugin(model_provider=host_model)
response = plugin.project(request)
```

模型调用函数接收 `observe` 和 `propose` 请求，并返回适配器契约要求的 JSON。已经提供 `adapters(task, documents)` 的客户端也可以直接传入，例如 `AgnesClient`。

Lantern 不会从本地进程探测 ChatGPT、Codex 或其他宿主会话正在使用的模型。宿主 Agent 需要把当前模型调用函数绑定到 `model_provider`，这样插件才能复用宿主的实时模型、会话权限和上下文策略。

Python 宿主可以在 `ProjectionRequest.rules` 中传入已经验证的 `Rule`。JSON 进程请求不接受可执行规则，进程宿主应通过 DSH 动态模块提供规则，避免把任意代码放进数据协议。

显式轴也可以接收 `quality_store` 和可选的 `axis_specs`。投影开始前会按轴指纹和
生命周期状态过滤不合格轴，未评级轴默认保留。若质量门控后没有可用轴，投影会返回
明确错误，不会静默运行空领域。

带规则的 Python 调用会经过完整的 `observe`、`propose` 和本地 `verify` 路径。模型只提出候选，规则的 `derive` 和 `verify` 仍由本地代码执行。

## DSH 动态模块

需要自动装载轴或能力时，把已有的 `DynamicModuleManager` 传给插件。

```python
plugin = ProjectionPlugin(modules=manager, registry=registry)
request = ProjectionRequest(
    subject="proposal",
    goals=("status",),
    capabilities=("status-lens",),
    facts={"status": "ready"},
)
response = plugin.project(request)
```

模块仍然经过发现、权限检查、审批、自动插拔和快照校验。投影期间模块集合发生变化时，`AgentRuntime` 会把结果标记为 stale，并要求重新投影。

## 稳定契约

- `PluginManifest` 描述插件身份、版本、能力和权限
- `ProjectionRequest` 描述主题、目标、轴、材料、限制和模块选择
- `ProjectionResponse` 返回 Lantern 结果、插件清单和运行 bundle
- `ProjectionPlugin.project()` 是宿主 Agent 的主要调用入口
- `ProjectionPlugin.save_bundle()` 通过 `JsonStateStore` 保存可回放运行状态

这组契约可以直接封装为 Python 插件，也可以映射到 stdio、HTTP 或 MCP 的 JSON 请求。未来的宿主适配器只需要转换任务和材料，不需要重复实现轴选择、证据链和验证机制。

## stdio JSON 接入

当前已经提供 JSON Lines 进程适配器。每行输入一个 JSON 对象，每行返回一个 JSON 对象。请求可以带 `id`，响应会原样回传这个 ID，便于宿主做并发关联和重试审计。适配器不会把调试信息写入标准输出。

```powershell
@'
{"operation":"describe"}
{"operation":"project","request":{"subject":"demo","goals":["amount"],"axes":[{"key":"amount","question":"what is the amount"}],"facts":{"amount":3}}}
{"operation":"architecture","request":{"layers":["kernel"]}}
{"operation":"evidence","request":{"bundles":[]}}
{"operation":"distill","request":{"subject":"demo","goals":["status"],"axes":[{"key":"status","question":"what is the status"}],"facts":{"status":"ready"}}}
'@ | uv run python -m lantern.plugin_host
```

`describe` 返回核心 `PluginManifest` 和 host operation 清单。`project` 接收
`ProjectionRequest` 的 JSON 形状，并返回 `ProjectionResponse`。`architecture`、
`evidence`、`distill`、`axis_quality`、`relations` 和 `conditions` 是不需要模型的
本地 operation。模型提供方默认为确定性输入。
需要使用 Agnes 时，可以把 provider 设为 `agnes`，或在启动进程时指定默认 provider。

host 可以通过 `--state-dir` 配置 distill 状态目录。`distill` 请求传入 `store_key`
时会保存版本化状态。后续请求传入同一个 `store_key` 和 `restore: true`，host 会
重新建立会话并校验保存的蒸馏摘要。未配置状态目录时，带 `store_key` 的请求会返回
结构化错误。

DSH bundle 会在自身生命周期内缓存相同参数的 `architecture` 查询。`evidence` 和
`distill` 仍然每次创建隔离的 host 进程，避免跨请求共享可变状态。

当前 host operation 与 DSH 工具的对应关系如下。

| operation | DSH 工具 | 主要输入 |
| --- | --- | --- |
| `describe` | host 元数据接口 | 无 |
| `project` | `lantern_project` | subject、goals、axes、documents 或 facts |
| `architecture` | `lantern_architecture` | 可选 layers |
| `evidence` | `lantern_evidence` | bundles、可选 filters |
| `distill` | `lantern_distill` | subject、goals、axes、facts |
| `axis_quality` | `lantern_axis_quality` | store、specs、feedback、statuses |
| `relations` | `lantern_relations` | counts、errors |
| `conditions` | `lantern_conditions` | fit/validation tables 或 candidates |

`distill` 的恢复请求可以只提供 `store_key` 和 `restore: true`，其余蒸馏输入会从
状态目录中的版本化种子恢复。

```powershell
$env:AGNES_API_KEY = "你的密钥"
@'
{"operation":"project","provider":"agnes","model":"agnes-3.0-flash","request":{"subject":"demo","goals":["status"],"axes":[{"key":"status","question":"what is the status"}],"documents":{"source":"The project status is ready."}}}
'@ | uv run python -m lantern.plugin_host
```

错误也使用 JSON 返回，并带有 `ok=false`、错误码和安全消息。单行格式错误不会终止后续请求。当前 stdio 适配器是跨进程接入层，HTTP 和 MCP 适配器继续复用这份协议。
