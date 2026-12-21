# Lantern DSH 插件

这个目录是可链接到 DeepSeek Harness 的本地 bundle。bundle 名称是
`lantern-projection`，它把 Lantern 的七个工具注册到宿主 Agent，并让
`lantern_project` 通过 DSH 的 `ctx.llm.stream()` 调用当前 Agent 已选中的模型。

## 工具清单

| 工具 | 用途 | 是否调用模型 |
| --- | --- | --- |
| `lantern_project` | 执行多轴投影，生成证据和结论 | 是，使用宿主当前模型 |
| `lantern_architecture` | 查询 Lantern 的功能层和公开入口 | 否 |
| `lantern_evidence` | 合并 projection bundle 并按来源查询证据和 claim | 否 |
| `lantern_distill` | 从事实重建会话，蒸馏最小记忆并执行 replay/withhold | 否 |
| `lantern_axis_quality` | 记录轴反馈并计算质量分和生命周期状态 | 否 |
| `lantern_relations` | 计算二元表的 contrast 和 direction margin | 否 |
| `lantern_conditions` | 约简条件或按预算选择条件候选 | 否 |

工具参数都使用标准 JSON Schema。七个工具共享同一个 Python JSON-lines
host，`lantern_project` 之外的六个工具不会触发模型调用。

## 安装到 DSH

在 DSH 的插件管理器中安装本地目录 `D:\探索\dsh`。如果使用 profile 文件，
加入一个 `file:` 依赖并启用 bundle。安装或配置生效后重启 DSH，或者在启用
HMR 的 profile 中重新加载 bundle。

如果只想在本地 profile 做一次验证，可以使用仓库附带的
`profile.patch.yml`，例如 `dsh --profile web --patch D:\探索\dsh\profile.patch.yml`。
这个 patch 直接挂载本地插件文件，适合先验证工具注册和实时模型调用。

`cordis.patch.yml` 默认把 Lantern 根目录写成 `D:\探索`。复制仓库到其他位置时，
将 `root` 改为仓库根目录。`python` 可改成 Python 可执行文件的绝对路径。
如果要启用跨会话 distill memory，可以在 bundle config 中增加 `stateDir`，并在
调用 `lantern_distill` 时传入 `store_key`。后续会话使用同一个 `store_key` 和
`restore: true` 读取并校验保存的状态。

## 调用 `lantern_project`

让 Agent 传入主题、目标轴、证据文档和可选事实。下面的输入会让 Lantern 用当前
DSH 模型读取证据，并返回带证据链的结果。

```json
{
  "subject": "release-status",
  "goals": ["status"],
  "axes": [
    {"key": "status", "question": "what is the release status"}
  ],
  "documents": {
    "release-note": "The release status is ready."
  }
}
```

插件会从当前 Agent 的 `agent.model.current()` 读取 `provider`、`model` 和可选的
`reasoningEffort`。模型只负责 `observe` 和 `propose` 的结构化输出，规则派生、
证据校验、结果状态和 bundle 记录由 Lantern 本地代码完成。

## 调用本地工具

`lantern_architecture` 可以按 layer key 过滤，`lantern_evidence` 接收此前
`lantern_project` 返回的 bundle，`lantern_distill` 接收 facts、axes 和 goals。
这六个工具只使用本地确定性代码。

这些工具在 Python host 中对应八个 operation，其中 `describe` 是元数据 operation。

| operation | 对应工具 | 说明 |
| --- | --- | --- |
| `describe` | host 元数据接口 | 返回核心 `PluginManifest` 和 host operation 清单 |
| `project` | `lantern_project` | 执行投影和宿主模型桥接 |
| `architecture` | `lantern_architecture` | 返回功能架构 manifest |
| `evidence` | `lantern_evidence` | 建立证据索引并执行过滤 |
| `distill` | `lantern_distill` | 蒸馏记忆并检查回放和 withheld 轴 |
| `axis_quality` | `lantern_axis_quality` | 应用轴注册、反馈和生命周期状态 |
| `relations` | `lantern_relations` | 计算精确 contrast 和最小方向余量 |
| `conditions` | `lantern_conditions` | 执行条件约简或预算规划 |

## 当前边界

JSON 工具参数不承载可执行 Python `Rule`。需要动态规则时，先在宿主侧注册安全
模块，再通过 Python `ProjectionPlugin(modules=...)` 或后续 DSH 模块适配层接入。
插件子进程使用 DSH 的 `subprocess` 服务，遵守取消和清理生命周期。architecture
查询会在当前 bundle 生命周期内按参数缓存，相同查询不会重复创建 Python 子进程。
evidence 和 distill 仍保持每次调用的进程隔离。distill memory 只有在配置 `stateDir`
并传入 `store_key` 后才会跨会话保存。
