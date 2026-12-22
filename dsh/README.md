# Lantern DSH 插件

这个目录是可链接到 DeepSeek Harness 的本地 bundle。安装包名是
`lantern-dsh-plugin`，bundle 行 ID 是 `lantern-projection`。它把 Lantern 的八个工具注册到宿主 Agent，并让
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
| `lantern_review_operation` | 静态审查有依据的运算候选，不编译也不执行 | 否 |

工具参数都使用标准 JSON Schema。八个工具共享同一个 Python JSON-lines
host，`lantern_project` 之外的七个工具不会触发模型调用。

## 安装到 DSH

在 DSH 的插件管理器中安装本地目录 `D:\探索\dsh`。命令行安装可以使用
`dsh plugin --profile <profile> add D:\探索\dsh`，安装器会读取
`package.json` 的 bundle 声明并把 `lantern-dsh-plugin` 加入 profile。
安装或配置生效后重启 DSH，或者在启用 HMR 的 profile 中重新加载 bundle。

如果只想在本地 profile 做一次验证，可以使用仓库附带的
`profile.patch.yml`，例如 `dsh --profile web --patch D:\探索\dsh\profile.patch.yml`。
这个 patch 直接挂载本地插件文件，适合先验证工具注册和实时模型调用。

`cordis.patch.yml` 只是本仓库的可运行示例。复制仓库到其他位置或安装到另一台机器时，
如果使用源码，将 bundle 配置中的 `root` 改为仓库根目录，`python` 改为包含
`lantern-framework` 的 Python 可执行文件。如果先把 Python 包安装到虚拟环境，
`python` 指向该环境即可，`root` 只需是可访问的工作目录。也可以设置
`LANTERN_ROOT` 和 `LANTERN_PYTHON` 环境变量，让默认配置在 headless 启动中生效。
这个 npm bundle 不会替宿主安装 Python 运行时或写入凭据。
需要独立安装 Python 核心时，可以在仓库根目录执行 `python -m pip install .`，再让
`LANTERN_PYTHON` 指向同一个解释器。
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
这七个工具只使用本地确定性代码。

跨调用时，`lantern_project` 可指定 `actor_id`、`material_version` 和 `invocation_id`。
默认每次分配新调用标识。同一次调用重试时可以复用原标识，输入或结果变化要另开一次调用。
请把完整的 `bundle` 原样交给 `lantern_evidence`。索引把来源方的 `verified` 显示为
`candidate`，并注明 `source_reported_verified`。`source_count` 只统计去重后的来源标识。
需要重新核对材料时可用 [Python 协作接口](../lantern/PLUGIN.md)。

`lantern_conditions` 的 `validated` 模式要求同时传入 `validation_counts` 和
`validation_errors`。提供两组可比的 `fit_sample_ids` 与 `validation_sample_ids`
可检查样本重叠。只有分区声明时请查阅 `validation_basis`，避免把来源名称当作独立性证明。
`lantern_distill` 启用持久化后，私有目录会保存输入事实。旧 v1 记录需用原始可信材料重新生成。

这些工具在 Python host 中对应九个 operation，其中 `describe` 是元数据 operation。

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
| `review_operation` | `lantern_review_operation` | 审查不可执行的运算候选 |

## 当前边界

JSON 工具参数不承载可执行 Python `Rule`。需要动态规则时，先在宿主侧注册安全
模块，再通过 Python `ProjectionPlugin(modules=...)` 或后续 DSH 模块适配层接入。
插件子进程使用 DSH 的 `subprocess` 服务，遵守取消、超时和清理生命周期。系统提示会在
工具可见时说明 Lantern 的适用场景，但普通任务仍由宿主 Agent 自己决定是否调用。architecture
查询会在当前 bundle 生命周期内按参数缓存，相同查询不会重复创建 Python 子进程。
evidence 和 distill 仍保持每次调用的进程隔离。distill memory 只有在配置 `stateDir`
并传入 `store_key` 后才会跨会话保存。
