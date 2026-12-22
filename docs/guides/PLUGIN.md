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

DSH 主会话通过[系统提示词](../../dsh/README.md#从用户问题生成第一批轴)从用户问题提出当次观察轴，填入已有的 `axes` 和 `goals`。Python 与 JSON 接口接收结构化输入。每根观察轴只负责核对一个可摘录的值，宿主须根据证据另行判断解释是否成立。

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

## 独立适配器的最小要求

一个可以单独安装到 Agent 的适配器只需要完成四件事。

1. 把宿主任务转换成 `ProjectionRequest`，并为每份材料提供稳定的来源键和版本标识。
2. 把宿主当前模型包装成 `observe` / `propose` 结构化调用，保留宿主的取消、权限和模型选择。
3. 把 `ProjectionResponse` 作为结构化工具结果返回，至少保留 `result`、`manifest` 和 `bundle`。
4. 在宿主自己的状态系统中保存 `bundle`，或明确丢弃它。不能把未经核查的模型文本直接写入长期记忆。

适配器不应复制 Lantern 的规则、证据或验证实现。没有模型能力时仍应提供
`describe` 以及 `architecture`、`evidence`、`distill`、`axis_quality`、`relations`、
`conditions` 和 `review_operation` 等确定性 operation。这样 Agent 可以先检查能力和已有证据，
再决定是否发起模型投影。

DSH 的实现位于 `dsh/lantern-plugin.mjs`。它是一个无第三方依赖的 Cordis bundle，
通过 `ctx.subprocess` 启动 `lantern.plugin_host`，通过 `agent.model.current()` 冻结当前模型路由，
并将 `observe` / `propose` 请求桥接回同一个 Agent。安装包只包含 JS bundle 和 patch，
Python 核心可以使用源码 checkout，也可以预先安装到虚拟环境。项目根目录与解释器由
bundle 配置或 `LANTERN_ROOT`、`LANTERN_PYTHON` 提供。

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
`evidence`、`distill`、`axis_quality`、`relations`、`conditions` 和
`review_operation` 是不需要模型的本地 operation。模型提供方默认为确定性输入。
需要使用 Agnes 时，可以把 provider 设为 `agnes`，或在启动进程时指定默认 provider。

host 可以通过 `--state-dir` 配置 distill 状态目录。`distill` 请求传入 `store_key`
时会保存版本化状态。后续请求传入同一个 `store_key` 和 `restore: true`，host 会
重新建立会话并校验保存的蒸馏摘要。v2 的 `result_digest` 覆盖版本、输入、结果和依赖。
私有状态目录包含原始 facts，请按材料权限保护。v1 缺少结果摘要，需从可信原料重新执行。
未配置状态目录时，带 `store_key` 的请求会返回结构化错误。

### 从投影到本地复核

`project` 默认生成唯一的调用标识。需要重试时由宿主复用同一 `invocation_id`。
任务、工作区、主体、修订、材料版本、领域版本、参与方和调用标识共同确定投影身份。
`projection_completed` 事件的 `provenance` 记录输入指纹和每条答案实际获得支持的路径。
重复投递同包会去重，同标识异内容会被拒绝。摘要只用于检查一致性，不能证明外部来源可信。

`evidence` 仅用于查询。来源自报为 `verified` 的结论进入索引后是 `candidate`，
原始声明保存在来源事件和 `reason="source_reported_verified"` 中。旧包只可查询。
跨进程传输请保留 JSON 数值类型、标识和嵌套引用，避免手工摘抄 bundle。

Python 宿主可通过 `coordinate_projections` 对多次投影做独立复核。
`readers`、领域规则和预算来自本地可信代码。下面以一个确定性读取器演示一次复核。

```python
from lantern import (AgentTask, Axis, Lantern, ProjectionPlugin, ProjectionRequest,
                     Task, coordinate_projections)
from lantern.framework import Observation

axis = Axis("state", "状态是什么")
domain = Lantern((axis,), version="v1")
task = Task("验收", ("state",))
agent = AgentTask("job", "核对状态", budget=2)
response = ProjectionPlugin().project(ProjectionRequest(
    task.subject, task.goals, task_id=agent.task_id, actor_id="reader",
    version=domain.version, axes=(axis,), facts={"state": "完成"}))
bundle = response.to_dict()["bundle"]
report = coordinate_projections(agent, task, domain, [bundle, bundle],
    readers={"reader": lambda task, axis: Observation("known", "完成", task.subject)})
assert report["answers"] == {"state": "完成"}
assert report["support"] == {"state": 1} and report["spent"] == 1
```

对照明细见 `verified`、`conflicts` 和 `rejected`。同源转载可在 `Task.origins`
登记共同原件。传入 `withdrawn` 中的证据编号或根来源编号会排除相关路径。
预算限制本轮复核读取，生成原投影的成本单列。该函数只协调本进程内的结果，
不会代替宿主启动其他 Agent，DSH 工具数量仍为八个。

### 用互补的原始观察再做一次投影

如果两次 `project` 分别回答了流入量和流出量，宿主可以调用
`coordinate_projections(..., reproject=True)`，用本地登记的规则求净变化。
默认模式仍只复核直接提交的目标结论。需要分批复核时使用同一进程内的
`ReprojectionSession`，如下例所示。

```python
from lantern import (AgentTask, Axis, Lantern, Principle, ProjectionPlugin, ProjectionRequest,
                     ReprojectionSession, Rule, Task)
from lantern.framework import Observation

axes = (Axis("inflow", "流入多少"), Axis("outflow", "流出多少"))
principle = Principle("balance", "算术", "净变化等于流入减流出", "同一时段和单位",
                      "加回流出量应还原流入量", "无法还原流入量", "整数减法定义")
rule = Rule("balance", ("inflow", "outflow"), "net", "净变化多少", principle,
            lambda v: v["inflow"] - v["outflow"],
            lambda v, net: net + v["outflow"] == v["inflow"])
domain = Lantern(axes, (rule,), version="v1")
agent = AgentTask("job", "核对净变化", budget=2)
task = Task("本期", ("net",))
readers, bundles = {}, []
for axis, source, value in zip(axes, ("入账表", "出账表"), (7, 3)):
    def read(task, requested, key=axis.key, source=source, value=value):
        assert requested.key == key
        return Observation("known", value, source)
    readers[axis.key] = read
    request = ProjectionRequest(task.subject, (axis.key,), axes=(axis,), version=domain.version,
                                task_id=agent.task_id, actor_id=axis.key)
    bundles.append(ProjectionPlugin().project(request, reader=read).to_dict()["bundle"])

session = ReprojectionSession(agent, task, domain, bundles, readers=readers)
paused = session.advance(max_reads=1)
assert paused["status"] == "paused" and not paused["answers"]
result = session.advance()
assert result["answers"] == {"net": 4}
assert result["support"]["net"] == 2 and not result["confirmed"]
assert result["spent"] == 2 and result["checks"] == 1
```

- 各角色可以只提供自己负责的轴。任务范围和版本必须一致，领域不同的提交还需要匹配本地轴定义的 `axis_digests`。只接收本地重新读到、来源和值均一致的直接观察。规则、旧答案和回调不能从包里导入执行。
- `inputs` 保存已核实的输入引用，`needs` 指出缺口。`paths` 记录推导用到的轴、角色、原件、结论、证据和规则引用。`support` 统计不重复的原件，`confirmed` 要求至少两条支持路径不共享原件。本例有两份材料、一个推导。若指定 `confirm=("net",)`，答案会保留待核实。
- `conflicts` 记录同一轴的不同值，`rule_conflicts` 记录规则冲突及输入链。`withdrawn` 可传证据、结论、材料或原件的编号。撤回时使用更新后的清单重新创建会话。
- `max_reads` 限制本次调用次数，`spent` 累计复核的轴成本，失败的读取也计费。重复推进已完成的会话只返回结果副本。暂停仅支持同一实例，进程退出后需重新复核。要统一计费，请从总预算扣除首次投影的成本，再传入剩余的 `Limits(read_budget=...)`。

在仓库根目录执行 `python -m lantern.studies.coordination_study` 可重跑[六组对照](../project/SYSTEM_AUDIT.md)，无需模型或网络。

### 条件验证、候选激活与对照

- `conditions` 的独立验证需完整的拟合表和验证表。`validation_basis` 区分
  `fit_only`、`declared_sources`、`disjoint_sample_ids`、`overlapping_sample_ids`、
  `incomplete_sample_ids` 和 `unknown`。样本编号需在两组间可比，每条样本一个唯一编号。
  重叠不因开启内部检查而放行。`allow_internal_validation` 只接受布尔值。
- [候选运算生命周期示例](OPERATION_LIFECYCLE.md)演示 `OperationCatalog`、必保目标、休眠、唤醒和跨进程重建。`review_operation` 会保留候选的 `catalog_fingerprint` 参与摘要计算。实际登记与审批只在 Python 宿主发生。
- `review_operation` 只检查不可执行数据。Python 的 `generate_candidates` 可以用
  `bindings` 限制原理可用的模板。实际试用需要 `input_keys`、可信工厂和两组互斥样本。
  `manager.trial(proposal, factory, samples)` 的样本按 `PartitionIdentity` 映射到
  `{sample_id: (facts, expected)}`。只有本管理器产生的通过记录可交给
  `manager.activate(graded, factory, version="v1")`。父版本由 `parent` 指定，
  `owner` 只标识操作者。新任务使用 `active_domain`，历史回看用 `resolve`。
  `restore_bundle` 需要宿主提供每个版本的原始提案、可信工厂和试用材料并重新核对。
- `ExperimentMatrix(split, strategies=..., samples=..., budget=...)` 在运行前固定对照。
  用 `record(result, predictions=...)` 逐策略保存预测，弃答填 `None`，最后一次性
  `finalize_labels(labels)`。只提交汇总分数的旧接口无法核查样本对应关系，
  报告标为 `reported_aggregates`。分数相同先比覆盖，再比轴数和成本，完全相同则并列。

### 按分支决定还要读哪些轴

Python 宿主可用 `ProjectionTable.compile` 登记一张完整的二分表。值用非空文本表示需要保留的状态，例如两个视角的有序判断。位的顺序与 `axes` 一致，条件编号从 0 开始。`frequencies` 只影响提问顺序，未见组合仍须声明。表有 `2^n` 个组合，适合小范围复核。

```python
from itertools import product
from lantern import Axis, Lantern, Limits, ProjectionTable, Task
from lantern.framework import Observation

axes = (Axis("changed", "来源有更新吗"), Axis("agrees", "新旧结果一致吗", cost=2))
states = {(a, b): "沿用" if not a else ("一致" if b else "冲突")
          for a, b in product((0, 1), repeat=2)}
table = ProjectionTable.compile(axes, states)
assert table.retained == ("changed", "agrees")
assert table.state_for({"changed": 0}) == "沿用"
assert table.state_for({"changed": 1}) is None
assert table.minimal_support({"changed": 0, "agrees": 1}).retained == ("changed",)

app = Lantern(axes, version="review-1")
def reader(task, axis):
    return Observation("known", {"changed": 1, "agrees": 0}[axis.key], "记录")
session = app.session(reader=reader)
session.ask(Task("本期", ("changed",)), limits=Limits(read_budget=0))
bound = session.condition_tree(table)
paused = bound.advance(read_budget=1)
assert paused.status == "read_limit" and paused.label is None
result = bound.advance(read_budget=2)
assert result.label == "冲突" and result.read == ("agrees",)
```

- `retained` 是在全部组合上都能复现状态的最小固定轴集。`tree.evaluate(read)` 接受条件编号并逐次索取整数 0 或 1。`tree_complete=False` 表示搜索超限，顺序回退仍保留状态，不再声称成本最优。
- 绑定会话时会核对每个轴的完整定义。`read_budget` 只限制本次新读取，复用缓存不扣费。会话条件结果只供复核，不写入正式答案。`minimal_support` 仅从已读值中找依据，未确定返回 `None`，搜索未完成时返回可复算子集并标记 `optimal=False`。
- `advance(answers={0: 0})` 显式提供的回答只供本次绑定使用。若另一条路径随后读到了相反证据，原绑定再次执行时返回 `stale` 和 `evidence_changed`，不给出标签。会话因争议清空证据时，原绑定也会失效，即使之后恢复到同一对象和修订号。重新绑定即可基于当前记录复核。
- `ExperimentSplit(sample_ids=...)` 可按拟合、校准、验证、测试的顺序传入四组样本编号。每组 `PartitionIdentity.fingerprint` 必须与排序后编号的 `fingerprint` 相同。原件同源时仍保留真实来源，`split_basis` 标明采用哪种核查。
- 冻结实验时设置 `ExperimentMatrix(..., reference="full")`，各策略的 `record` 还要提供逐样本的 `states` 和 `dependencies` 摘要。`snapshot()` 在计分前返回摘要。最终预测或完整判断与参考策略不同的行计入 `reference_differences`，有偏差的策略不能胜出。详见[多轴精简实验](../research/projection/PROJECTION_STUDY.md)。

### 递归组合局部投影

当不同路径会用到同一份证据时，先用 `ProjectionNode` 声明每张小表，再用 `ProjectionNetwork.compile` 指定需要保留的输出。原始轴使用整数 0 和 1，节点输出使用非空文本。`None` 留给还无法确定的判断。共享同一观测时必须使用同一个原始轴标识。

```python
from itertools import product
from lantern import Axis, Lantern, Limits, ProjectionNetwork, ProjectionNode, Task
from lantern.framework import Observation

axes = (Axis("x", "原始证据支持吗", cost=2),)
left = ProjectionNode("left", ("x",), {(0,): "反对", (1,): "支持"})
right = ProjectionNode("right", ("x",), {(0,): "支持", (1,): "反对"})
check = ProjectionNode("check", ("left", "right"), {
    (a, b): "一致" if a == b else "冲突"
    for a, b in product(("支持", "反对"), repeat=2)
})
nodes = (left, right, check)
summary = ProjectionNetwork.compile(axes, nodes, outputs=("check",))
assert summary.state_for({}) == {"check": "冲突"}
assert summary.support({}) == ()

detail = ProjectionNetwork.compile(axes, nodes, outputs=("left", "right", "check"))
assert detail.state_for({}) is None
assert detail.inspect({}).pending == ("x",)
planned = detail.plan_independent({"x": (4, 9)})
assert planned.expected_cost == 2

app = Lantern(axes, version="network-1")
session = app.session(reader=lambda task, axis: Observation("known", 1, "原件"))
session.ask(Task("本期", ("x",)), limits=Limits(read_budget=0))
review = session.projection_network(planned)
assert review.advance(read_budget=1).status == "read_limit"
result = review.advance(read_budget=2)
assert result.state == {"left": "支持", "right": "反对", "check": "冲突"}
assert result.spent == 2 and planned.support(result.observed) == ("x",)
after = review.advance(withdraw=("x",))
assert after.state is None and after.review.states["check"] == "冲突"
assert session.projection_network(planned).advance(read_budget=0).state == result.state
```

- 每个节点的 `rows` 必须覆盖输入各自取值域的全部组合，包括因共享证据而实际不会同时出现的组合。编译会排除这些不可能分支。未登记输入、循环、重复名称和缺项都会报错。
- `inspect` 给出各节点已经确定的状态和仍能改变受保护输出的原始轴。`state_for` 仅在全部受保护判断确定后返回映射。`support` 返回一组无法再单独删项的已读依据，不保证数量全局最少。
- `ProjectionNetwork.factor(table, {"left": ("a", "b"), "right": ("c",)})` 从已有三轴 `ProjectionTable` 按分块提取最少类别，默认汇聚输出名为 `combined`。大问题可以直接登记局部表，不需要事先生成整表。
- 默认按读取费用再按原始轴顺序提问。`plan_independent` 返回新网络，计数按每轴取 0 和取 1 的次数成对提供，省略计数时采用均匀分布。`expected_cost` 是该分布下从空缓存开始、读数都能取得时的期望费用。原网络没有这个估计值。
- 编译的 `work_limit` 默认 100,000 个输入元组。附加成本计划默认最多展开 `cell_limit=4096` 行、搜索 `search_limit=10000` 个子问题。超限抛出 `OverflowError`。计划超限后仍可用原网络。
- `advance` 的预算只限制本次新读。`evidence` 保留观测来源。`withdraw` 在当前复核中持续排除这些读数，原会话的历史不会被删除。会话证据被清空时，旧复核返回 `stale`。复核结果不写入正式答案。

[数学论证](../research/projection/PROJECTION_COMPOSITION.md) · [局部计划的成立条件](../research/projection/PROJECTION_COST.md) · [规模与读取对照](../research/projection/COMPOSITION_STUDY.md)

### DSH 工具与操作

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
| `review_operation` | `lantern_review_operation` | candidate、operators |

`distill` 的恢复请求可以只提供 `store_key` 和 `restore: true`，其余蒸馏输入会从
状态目录中的版本化种子恢复。

```powershell
$env:AGNES_API_KEY = "你的密钥"
@'
{"operation":"project","provider":"agnes","model":"agnes-3.0-flash","request":{"subject":"demo","goals":["status"],"axes":[{"key":"status","question":"what is the status"}],"documents":{"source":"The project status is ready."}}}
'@ | uv run python -m lantern.plugin_host
```

错误也使用 JSON 返回，并带有 `ok=false`、错误码和安全消息。单行格式错误不会终止后续请求。当前 stdio 适配器是跨进程接入层，HTTP 和 MCP 适配器继续复用这份协议。
