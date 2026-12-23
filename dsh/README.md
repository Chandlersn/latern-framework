# Lantern DSH 插件

这个目录是可链接到 DeepSeek Harness 的本地 bundle。安装包名是
`lantern-dsh-plugin`，bundle 行 ID 是 `lantern-projection`。它把 Lantern 的八个工具注册到宿主 Agent，并让
`lantern_project` 通过 DSH 的 `ctx.llm.stream()` 调用当前 Agent 已选中的模型。

## 目录分工

| 位置 | 用途 |
| --- | --- |
| [lantern-plugin.mjs](lantern-plugin.mjs) | Cordis 入口、工具注册和本地架构查询缓存 |
| [lib/guidance.mjs](lib/guidance.mjs) | 按本次可用工具加载系统提示词，注册 DSH 调用信号 |
| [lib/tools.mjs](lib/tools.mjs) | 工具名、操作、参数和结果格式 |
| [lib/bridge.mjs](lib/bridge.mjs) | 当前模型选择、JSON Lines、超时与子进程清理 |
| `studies/` | 研究题面、会话观察、有限对照与离线复核 |
| `tests/` | 回归测试和手动运行对照的命令入口 |

安装包需要入口和整个 `lib/`。研究题、标准答案、测试与 Python 代码留在仓库中。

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

在 DSH 的插件管理器中安装仓库下的 `dsh/` 目录，或在仓库根目录运行
`dsh plugin --profile web add ./dsh`。安装器会把 `lantern-dsh-plugin` 加入 Web profile。
这个 npm bundle 不包含 Python 运行时和 Lantern 的 Python 源码。

主会话和子代理共享宿主加载的插件。每次启动 Python 时，插件用 `root` 作为工作目录，
用 `python` 作为解释器。请为两者指定绝对路径，确保在该目录下能导入 `lantern.plugin_host`。
源码安装可直接从仓库根目录导入。如果用 `python -m pip install .` 独立安装了包，
`root` 也可选其他可访问的目录。Windows 上裸命令 `python` 可能指向 WindowsApps 占位符。

### 临时启动

在包含 `.venv` 的源码根目录打开 PowerShell，设置变量后从**同一个终端**启动宿主。

```powershell
$env:LANTERN_ROOT = (Resolve-Path .).Path
$env:LANTERN_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $env:LANTERN_PYTHON -c "import sys, lantern.plugin_host as h; print(sys.executable, h.__file__)"
dsh web
```

若目标 profile 还没有安装 bundle，可将最后一行换成
`dsh --profile web --patch ./dsh/profile.patch.yml`，直接加载补丁旁的入口文件。
已安装 bundle 的 profile 无需再次插入插件。

### 固定一个 Web profile 的配置

从快捷方式启动 DSH 时，可在本机 `~/.dsh/profiles/web/cordis.patch.yml` 中按 ID 覆盖
已安装的插件。将下面两个路径替换为本机值。DSH 会整体替换该行的 `config`，
请一并保留已配置的 `stateDir` 等选项。这里填写的路径优先于环境变量。

```yaml
- id: lantern-projection
  name: lantern-dsh-plugin
  config:
    root: '<Lantern 源码根目录的绝对路径>'
    python: '<虚拟环境中 Python 解释器的绝对路径>'
    maxTokens: 1024
    timeoutMs: 120000
```

重启 DSH 宿主后，在另一个工作目录的子代理中调用
`lantern_architecture({"layers":["foundation"]})`，确认 `manifest.layers[0].key` 为 `foundation`。
`--dump-config` 显示重新读取的配置，不能证明正在运行的进程已加载新代码。
仅在子代理终端设置环境变量也不会改变已启动宿主的环境。

| 现象 | 检查项 |
| --- | --- |
| `Lantern needs …` | 在启动宿主的环境或本机 profile 中补齐指出的字段 |
| `ModuleNotFoundError` | 在配置的 `root` 下用配置的 `python` 执行上面的导入检查 |
| `TimeoutError` | 查看操作耗时和 `timeoutMs` |

子进程异常关闭时，错误会附上可用的退出码或信号以及 Python stderr 的最后 4096 个字符。
截断时保留末尾的异常信息。分享日志前请检查其中的本地路径或其他敏感内容。

如果要启用跨会话 distill memory，可以在 bundle config 中增加 `stateDir`，并在
调用 `lantern_distill` 时传入 `store_key`。后续会话使用同一个 `store_key` 和
`restore: true` 读取并校验保存的状态。

## 从用户问题生成第一批轴

第一阶段只迭代[宿主系统提示词](lib/guidance.mjs)，由 `tool:lantern` 在 `lantern_project` 可用时加载。用户可以直接描述要解决的问题，无需先提供轴名。宿主 Agent 在构造工具参数时完成选轴，这一步不单独请求模型。

1. 根据用户的目标，考虑哪些不同的观察会改变判断。结合已有学科知识提出可核查的问题，保留能推翻初步解释的证据。用户指定的轴和范围优先。
2. 逐项追问，如果所有读数都一样，判断仍可能相反吗？若有两种解释，沿着有依据的关系寻找它们产生不同预测的条件。检查误差范围和共同前提，保留只有合在一起才有用的问题。找不到可查原件时，说明还要测什么，以及测到什么才能区分。若两者都解释不了已有记录，保留冲突。若多个原因可能并存，检查联合解释，分开报告共同成立的事实、未定项和仍然允许的组合。
3. 每次只试着去掉一问，再检查剩下的提问能否保留关键区别和必要出处。对象、口径、含义和原始来源一致时才复用读数。核对多份记录时，按原始来源分开提问，写清记录、字段和必要的时间或单位。无需凑够固定数量或遍历学科清单。
4. 把每个观察写成一个 `key` 和一个可从材料直接摘录单个值的 `question`，组成 `axes`。把这次要核实的键列入 `goals`。原文进入 `documents`，只有已经独立核实的值可进入 `facts`。
5. Python host 把这些定义解析成当次请求的 `Axis`。投影后由宿主逐一核对引文所指的记录和字段，再区分原文、推断、缺失与冲突。没有可用证据时说明缺哪份材料，简单问题仍可直接回答。
6. 有些问题只决定下一步该查哪里。保留这类问题，结合来源可用性和成本决定先问什么。核实读数后再安排下一次调用。缺失、冲突或未核实的读数不能用来选分支。
7. 明确缺失时，在剩余权限和预算内另找有效来源。前提被撤回时，用仍有效的原始证据重新考虑先前排除的可能。没有有用的核查可做时，列出剩余分歧和未完成的指定核查，即使已经得出结论也保留后者。

多条路径看似独立时，先逐项假设某个共同读数、关系、原理或原件不可用，再看每个目标是否仍有核查路径。取证中遇到失败或来源变化时，保留已核实读数和已付费用，重新安排下一问。取证后报告实际暴露的共同依赖和待查项。DSH 侧通过系统提示引导这一判断。[精确的费用与路径比较、动态重规划](../docs/research/axes/CLIS_SELECTION.md)由 Python 宿主在已有关系网上显式调用。

准备结束时，先核对用户指定的直接读数，再检查未读路径是否可能改变任一目标或造成中间量冲突。还有多项可查时，比较只改变一个读数的情况，并计入查齐整条路径的费用。取值范围不明时保留待查项。DSH 提供这些提示，未新增工具。Python 宿主可另行启用[有限范围内的停止检查](../docs/research/axes/CLIS_STOPPING.md)与[预算内追问](../docs/research/axes/CLIS_QUESTIONING.md)，本地试算不调用模型，假设取值不能作为引文或证据。

涉及 [CLIS](../docs/theory/CLIS.md) 时，提示词引导宿主列出候选关系的情境、操作、迁移、边界、验算和来源。提取出的节点与边须等待人工确认。每次结果最多复核两层，每层给出动作或结论。DSH 没有写图或批准工具，建图与修订由 Python 宿主的人工复核通道处理。

例如，日志和签收单对同一次交付各有记载。分别读取两边日期后，即使日期不同，工具也可能返回 `resolved`，因为两个读取目标都有值。用户要核对的是双方说法，宿主还需比较、引用两边并保留分歧。把待核实的日期直接放入 `facts` 会跳过原文摘录。

例如，同一份记录写着“批次甲原定周二交付。实际周四交付。退回原因是尺寸偏差。”

| 用户这次想判断什么 | 可提取的观察 | 需要保留的边界 |
| --- | --- | --- |
| 交付有没有晚于约定 | 原定哪天交付、实际哪天交付 | 两个日期可以摘录，是否延期由宿主比较 |
| 退回原因是否经复检确认 | 记录的退回原因、复检结论原文 | 可摘录尺寸偏差，材料未提供复检结论 |

表中问题只是例子。系统提示词不含这些领域和答案。第一轮选轴由宿主模型完成，程序检查参数和引文，不保证模型找全了所有有效维度。临时观察不会直接成为长期轴、学科规则或提示词更新。直接调用 JSON 接口的程序仍需构造参数。

### 验收方式

在仓库根目录运行以下命令。环境变量指向包含 DSH 依赖的安装根目录，未设置时只跳过真实 DSH 组装测试。

```powershell
$env:LANTERN_DSH_ROOT = 'D:\dsh'
node --test "dsh/tests/*.test.mjs"
```

也可以在 `dsh/` 中运行 `npm test`。测试覆盖真实 DSH 系统消息组装、工具范围、分来源的引文及缺失读数。[四题对照](../docs/research/axes/AXIS_PROMPT_STUDY.md)可以单独检查模型是否会自主选轴。运行 `node dsh/tests/axis-prompt-study.mjs` 仅预览题目，追加 `--live` 后才会通过当前模型在新会话中逐题执行。研究脚本会显式传入源码根目录和其下的 `.venv` 解释器，也可用上述两个环境变量覆盖。

[首轮复核](../docs/research/axes/AXIS_SELECTION.md)分开记录漏问、重复提问和引错材料。可先导出只含问题和来源名的标注表，再按标注与真实读取逐项对照。评分逻辑在仓库的 `studies/`，由 `tests/` 中的命令调用，不随插件加载。

[从难以区分的解释推出新问题](../docs/research/axes/AXIS_GROWTH.md)另有四道工单题。运行 `node dsh/tests/axis-growth-study.mjs --reference` 查看离线参照。改用 `--live` 才会调用宿主模型，按首次引文、剩余材料和全部工单分别核对。补测建议是否合理仍须人工判断。

[共同前提核查](../docs/research/axes/SHARED_PREMISES.md)考察所有解释都与材料冲突时，下一步能查什么。运行 `node dsh/tests/axis-premise-study.mjs --reference` 查看八组离线对照。正式提示只给核查方法，题目、冲突集和预测留在研究目录。

[多因并存](../docs/research/axes/PARTIAL_IDENTIFICATION.md)比较原件与独立记录能分别确认什么。运行 `node dsh/tests/axis-coexistence-study.mjs --reference` 查看十组离线对照。

[动态选轴](../docs/research/axes/ADAPTIVE_AXES.md)比较固定清单和逐项追问。运行 `node dsh/tests/axis-adaptive-study.mjs --reference` 查看五组预期路径。

[证据缺失后改选路径](../docs/research/axes/EVIDENCE_RECOVERY.md)区分缺失、前提撤回和未完成的指定核查。运行 `node dsh/tests/axis-recovery-study.mjs --reference` 查看离线路径。多因并存、动态选轴和改选路径三项研究用 `--live` 启动只读新会话时，会临时加载研究观察器，核对被截断的投影回包。观察器和离线求解器均不随插件发布。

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
需要重新核对材料时可用 [Python 协作接口](../docs/guides/PLUGIN.md)。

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
