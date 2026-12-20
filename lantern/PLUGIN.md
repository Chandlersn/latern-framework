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

模型调用函数接收 `observe` 和 `propose` 请求，并返回适配器契约要求的 JSON。已经提供 `adapters(task, documents)` 的客户端也可以直接传入，例如 `AgnesClient`。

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

这组契约可以直接封装为 Python 插件，也可以映射到 stdio、HTTP 或 MCP 的 JSON 请求。未来的宿主适配器只需要转换任务和材料，不需要重复实现轴选择、证据链和验证机制。
