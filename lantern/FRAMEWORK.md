# 灯笼认知框架 · 设计与接入

[项目入口](README.md) · [运行引擎](framework/engine.py) · [接口定义](framework/contracts.py) · [规则组合](framework/bindings.py) · [路径与自审](framework/routes.py) · [结构审视](framework/reflection.py) · [自动试用](framework/evolution.py) · [精简与重建](framework/retention.py) · [AI 适配器](framework/adapters.py)

**框架的目标是在给定问题和依据下，找出足以重新得到答案的最小一组维度。** 换问题时，先尝试从这些维度重建，再按缺口请求材料。能证明的范围由登记的规则、可用证据和搜索预算共同限定。

## 结构

[![灯笼运行架构。单次推理内可以重选路径，扩展领域后必须重新推导，连续提问只复用同一范围内的观察。](architecture.svg)](architecture.svg)

图中 01–04 是单次运行，05–07 是可选的领域迭代与结构精简。单次运行的每轮留下独立审计记录，下一轮从摘要重建。换版本试用时可以参考上一次核查的路径状态安排顺序，结论必须用原始证据重新推导。[按图查找各模块](README.md#框架架构)。

同一 `Lantern` 可以处理不同对象。每次运行限一个对象及一份材料版本，只有这一范围内的投影可以交叉。一个维度名代表一个确定语义。需要区分时间、观察对象或单位时，应使用不同的维度名和相应字段定义。

## 一、先搭领域，再放材料

| 接口 | 宿主需要定义的内容 |
|---|---|
| `Axis(key, question, cost=1)` | 能从材料中直接读取的原始问题，以及一次读取成本 |
| `Field(unit, role, scope)` | 单位、语义角色、可配对的对象或过程 |
| `Principle` | 学科、原理、条件、预期、反驳条件、可追溯出处 |
| `Operator` | 可作用于哪些角色和单位，产出何种类型，怎样推导与核查 |
| `Rule` | 绑定到具体输入和输出名的规则，可手工登记，也可自动组合 |
| `Task` | 对象、材料版本、目标、权重、必保项和需要不同来源交叉核实的目标 |
| `Limits` | 轮数、读取成本、候选核查次数、最终容量、允许损失、路径与精简搜索上限、复核范围 |

以下函数是组装入口。定义领域时无需提供样本、标签或模型密钥。

~~~python
from lantern import Lantern, Task, Limits

def build(version, axes, fields, operators, targets, depth=3, reserve=()):
    return Lantern.from_types(axes, fields, operators, targets,
                              version=version, depth=depth, reserve=reserve)

def inspect_plan(app, subject, revision, goals):
    task = Task(subject, tuple(goals), revision=revision)
    return app.plan(task).to_dict()
~~~

`axes` 是可观察问题的序列。`fields` 把每个原始问题名映射到 `Field`。`targets` 把自定义结果名映射到期望的 `Field`，名称与原始字段分开。`operators` 是已登记的运算序列。调用方无需预写每条表达式。角色应当足以区分语义不同的量，不能仅凭单位相同视为同一个结果。

组合时，字段、运算和目标的名称需避开 `(`、`)` 和 `,`，目标名还需避开 `=`。要直接询问原始字段，可将其名称写进 `Task.goals`。在 `targets` 中另起名称会要求一条有原理支撑的推导，同类型原始字段不会被自动当作答案。

**目标反推。** `from_types` 从目标的角色和单位查找可产出它的运算，递归查找各输入，直至到达同一对象的原始观察。中间表达式可以被多条路径共用。通往同一目标的不同表达式都要为该目标提供相同语义的答案。默认组合深度为 3，规则数上限为 256。超出规则数上限会报错，防止只保留部分路线却误认为已经搜完。

`plan()` 不读材料、不调用 AI，也不运行推导或验证函数。`layers` 列出推导层次，`routes` 按目标列出不依赖循环自证的路径，包括原始字段、规则顺序与读取成本。某个目标无法形成完整路线时，`gaps` 给出目标、缺失字段和原因，包括缺少合适输入、需要不同输入、缺少运算或达到深度边界。没有形成路径的目标仍可和其他目标一起提交。

### 新维度怎样产生

- **手工登记。** `Rule(key, inputs, output, question, principle, derive, verify, applies)` 接收确定的输入名和输出名。多个规则可以指向同一个输出，分别形成不同推导路径。回调只得到声明过的输入值映射。
- **按类型组合。** `compose` 在每一层匹配角色和单位，要求所属对象一致、输入位置对应不同维度。输出名由运算名和有序输入组成，下一层可把它当作新的输入。回调按位置接收有序值元组。输入维度分别成立就可以交叉，无需先证明各自单独具有预测力。
- **沿用已有领域。** `lantern.framework.schema_rules(schema, verify)` 使用 [已有原理库](theory.py) 的 `hypotheses` 生成可绑定的关系。直接观察仍由 `Axis` 提供。领域核查函数接收 `(hypothesis, values, candidate)`。此路径无需拟合分类阈值。

`applies(inputs)` 检查适用条件，`derive(inputs)` 计算候选值。缺少推导条件时可以返回 `None`。`verify(inputs, candidate)` 返回 `True` 才能进入下一轮，`False` 表示已否决，`None` 表示尚无充分依据。若要使用独立证据核查，应把相应字段也列入输入。登记函数应当确定、无副作用，不能从闭包偷偷读原始记录。程序能检查接口和重建结果，学科依据是否可靠仍需由领域负责人审查。

## 二、统一执行

~~~python
from lantern.framework import Limits, Task, Memory

def process(app, subject, revision, goals, facts, saved=None, confirm=(), reader=None, **options):
    task = Task(subject, tuple(goals), revision=revision, confirm=tuple(confirm))
    memory = Memory(**saved) if saved is not None else None
    result = app.run(task, facts, memory=memory, reader=reader, limits=Limits(**options))
    audit = result.to_dict()
    next_memory = result.memory.to_dict() if result.memory is not None else None
    return audit, next_memory
~~~

`facts` 是原始维度名到值的映射。允许非空文本、有限数值和布尔值，缺失用 `None`。宿主可直接传入事实，也可提供按需读取的 `reader(task, axis)`。两者同时使用时，已有值优先。

| 阶段 | 运行约束 | 在每轮 `Cycle` 中查看 |
|---|---|---|
| 观察 | 只向可达的原始问题请求证据，同一字段在一次运行内最多读取一次 | `observed` |
| 投影 | 把已有摘要和本轮观测形成同一对象的可用维度 | `projected` |
| 交叉 | 只有前提齐全的运算才开放 | `intersections` |
| 生成新维度 | 默认尝试全部就绪运算。提议器可给出优先顺序和可反驳的问题，引擎记录补查的规则 | `proposals`、`cross_checks` |
| 验证 | 核查适用范围和推导结果，同轮候选不能互相提供前提 | `reviews` |
| 精简 | 只允许使用已接受的推导关系重建目标 | `selection` |
| 再次投影 | 清除上一轮的工作值，用摘要中的值和规则编号重新推导、重新核查 | `restored` |
| 适时停止 | 目标得到回答且没有待核查的可行交叉，或已触及证据与资源边界 | `stop` |

### 怎样决定下一问

每次从每个待处理目标挑一条路径，比较它们合起来要读取的字段并集。先减少没有可用来源的字段，再依次减少读取成本、不同字段数和不同规则数。同一字段只计一次。已读材料不会重复收费。读到未知时，放弃本轮沿该路径的后续读取。规则被否决或无法核查时，只撤下依赖它的路径，随后从余下路径重新规划。

`cycle.requested` 是本轮选择，`request_cost` 是这些路径还需的字段成本，`result.spent` 是实际累计收费。只有完整比较了本轮组合且预算容得下时，`request_optimal` 才为真。它不保证所有未来追问的总成本最小。超过组合预算或剩余读取预算不够时，按必保项、权重和新增成本依次选路，并标明未证明最优。

`Limits.review` 默认是 `"all"`，即使已有一个答案，也继续尝试可用的竞争路径。设为 `"available"` 时，目标达到核查要求后只再使用已有值和已经提供的字段，额外读取可以省去。未执行的路线保留为 `pending`，不能把它们当作已同意的证据。

### 怎样判断两条路线是否真的提供了两份证据

`result.audit` 按目标列出路线及状态。每条路线都列出原始字段、规则、所用摘要项、来源编号、未取得的字段和被否决的规则。两条路线即使表达式不同，只要共用来源，就不能用这一对通过交叉核实。

| 目标审计状态 | 可以据此判断什么 |
|---|---|
| `one_path` | 有一条使用本次原始证据的支持路线 |
| `shared_sources` | 有多条新证据路线，但找不到来源集合互不相交的一对 |
| `disjoint_sources` | 找到来源不重叠的两条路线，`disjoint` 给出它们在 `paths` 中从零开始的下标 |
| `from_memory` | 可用的路线都依赖旧摘要 |
| `unsupported` / `awaiting_confirmation` | 缺少支持，或所需前提仍在等待交叉核实 |
| `conflict` | 该目标发生冲突，整次运行不提交答案 |

`Task.confirm` 可指定需要两条来源不重叠的支持路线的目标。普通目标仍允许一条已通过的路线。交叉核实完成前，下游规则不能使用该目标。自动组合时，同一表达式作为目标和中间维度时受同一约束。旧摘要不能充当新证据，指定项、相关前提和依赖它的结论会重新检查，无关的摘要仍能复用。无法确认时不导出含有暂定值的摘要。

同一份 `facts` 中所有字段共用一个来源编号。需要区分来源时，用 `reader` 返回带有来源编号的 `Observation`。同一原件的复印件或转述应归入同一编号。编号不重叠只是接口可检查的条件，不能证明来源在现实中独立，也不能排除不同材料共用一个错误假设。

**同一输出有两条已核查的路线却给出不同值时，整次运行以冲突停止。** 冲突记录仍可追溯。若预算不足以完成一条尚可执行的竞争路线，引擎也会暂缓提交可能有争议的答案。最终以 `result.status` 和 `result.answers` 为准。

## 三、结构审视与新维度猜想

**已经得到答案，也值得检查所有解释是否依赖同一个前提。** `app.reflect(task)` 只审视领域结构。`app.reflect(task, result)` 还会考虑本次核查失败的规则、缺失的材料和来源重叠。两种用法都不读取材料、不调用模型、不运行推导函数。传入的结果应来自相同框架版本和同一任务，包括对象、材料版本和核实要求。

`report.to_dict()` 可以供 AI 或宿主程序读取。报告保留任务标识、维度、规则和学科原理出处，不复制观测值、答案、材料引文或观测来源编号。

### 怎样区分缺口

| `report.findings` 中的原因 | 框架发现了什么 | 能采取的行动 |
|---|---|---|
| `needs_evidence` | 已有可用的问题，尚缺读数 | 按 `missing` 回查材料 |
| `missing_field`、`distinct_inputs` | 某个输入角色尚未定义，或同一运算缺少足够多的不同输入 | 沿登记的原理寻找完整的补充方案 |
| `no_operator`、`depth` | 缺少能产出目标的运算，或现有推导超过深度 | 检查备用运算，保留原有深度边界 |
| `single_path`、`shared_inputs` | 只有一条路径，或任意两条路径都共用原始字段 | 寻找两条在原始字段上不重叠的推导，`shared` 列出所有路径共有的字段 |
| `shared_sources`、`needs_sources` | 字段已经可以分开，材料来源仍有重叠或尚未得到独立核实 | 核对来源，后者表示任务明确要求交叉核实 |
| `blocked` | 现有推导都被核查挡住 | 排除 `blocked` 中的表达式及其别名，寻找其他有依据的路径 |
| `not_proposed`、`awaiting_confirmation` | 模型未提议，或上游结论仍待核实 | 保留未尝试状态，先处理原有路径 |
| `covered`、`resolved` | 结构上已有可用的核查路径，或运行后没有需要扩展的缺口 | 沿用现有领域 |

多条路线也可能两两相交，却没有一项贯穿全部路线。框架逐对检查，因此 `shared` 为空时仍可能出现 `shared_inputs`。普通目标得到一个合格答案后仍可提示可选的核查方向，原有 `result.answers` 不受影响。只有指定 `Task.confirm` 才会把两份来源不重叠的支持设为回答条件。

### 猜想怎样产生

1. `from_types` 保留所有登记过的运算签名，包含因缺少输入而未进入当前规则图的运算。可选的 `reserve` 接收领域负责人事先审核过的备用 `Operator`，启用前不会参与正常推导。
2. 从目标向前提追溯。仅对原理明确要求、没有已登记推导方法的原始角色提出观察问题。保留单位、对象和同一运算所需的不同输入数量。不会把待求目标、达到深度上限的中间量或旧观察的别名当作新证据。
3. 在临时结构中尝试补齐这些角色。只有能沿完整路径回到目标的方案才进入 `report.hypotheses`。缺少两个前提时，猜想会一起列出两者。已知推导失败的表达式不能为新猜想作证。
4. 每个猜想的 `requests` 给出待观察维度，`activate` 给出所需备用运算，`routes` 给出路径。`steps` 逐步列出输入、输出、运算、字段类型和原理。依据、条件、预测和反驳标准可从 `step.principle` 读取。直接用手工 `Rule` 搭建的领域可以诊断结构，缺少类型签名时不会生成新角色。

### 采纳后重新核查

~~~python
def inspect_structure(app, task, result=None, limits=Limits()):
    report = app.reflect(task, result, limits=limits)
    return report, report.to_dict()

def adopt(app, report, new_version, selected=None, axes=None):
    if not report.complete or not report.hypotheses:
        return None
    return app.expand(report, version=new_version, selected=selected, axes=axes)
~~~

`report.recommended` 是从零开始的候选下标。框架为每个能提出方案的目标选择一项，依次最小化不同新增观察数、启用的运算数、不同推导步骤数。多个目标能共用同一新增维度时只计一次。超过 `Limits.search_limit` 时改为逐项选择，标记 `optimal=False`。最优性只涉及列出的候选和这三个指标，不能据此判断真实的解释力。

采纳时默认使用推荐组合，也可用 `selected` 指定下标序列。默认问题使用 `ask_1` 等临时名称，读取成本为 1。可传入 `axes={request.key: Axis(...)}` 绑定领域中的实际名称、问法和成本。引擎重新检查所选猜想和已登记原理，生成一个新版本的领域，旧版本保持原样。新字段和运算会参与整个领域的重新编译，因此其他目标也可能获得新路径。

使用 `new_app.run(task, facts, reader=reader)` 重新读取和核查。旧摘要不能跨领域版本使用。新观察是否可测、材料是否存在、不同来源是否真正独立仍需检查。即使原始字段完全不重叠，来自同一文档的两组值仍然无法通过来源核实。

遇到冲突、超出适用范围或资源耗尽时，报告保留停止原因，`complete=False`，不给出扩展建议。临时规则数、路径展开和成对比较也有上限，分别受 `max_rules` 与 `Limits.route_limit` 约束。`complete=True` 表示在设定边界内完成了审视，部分目标仍可能没有候选。

## 四、自动试用与取舍

`app.run` 只使用现有领域。`app.evolve` 允许框架围绕本次任务自动试用新维度，原来的 `app` 始终不变。若初始领域已能回答全部目标，前三种策略停止扩展。需要继续寻找更短的证明时显式选用 `minimal`。若要求某项答案有独立来源核实，在 `Task.confirm` 中明确列出该目标。

| `strategy` | 如何继续 | 适用情形 |
|---|---|---|
| `"greedy"`（默认） | 保留第一个有效改动，从它继续审视 | 优先减少试用次数 |
| `"joint"` | 比较初次审视给出的改动及其并集 | 需要同时采用多项改动，或多个目标可以共用维度 |
| `"adaptive"` | 每个取得新答案的版本都可再次审视，仍可回到其他分支 | 后续问题依赖前提的核实结果，第一步的价值可能要等下一步才能判断 |
| `"minimal"` | 从原领域同时试用替换路径及其组合，比较完成推导所需的全部原始观察 | 已有答案也值得精简，允许为此增加探索成本 |

~~~python
from lantern.framework import Limits

def improve(app, task, reader, facts=None, proposer=None, bind=None,
            limits=Limits(), max_trials=8, max_new_axes=None):
    outcome = app.evolve(task, facts, reader=reader, proposer=proposer,
                         bind=bind, limits=limits, max_trials=max_trials,
                         max_new_axes=max_new_axes)
    return outcome.app, outcome.result, outcome.to_dict()
~~~

### 默认的逐步模式

1. 先运行原领域，记录当前答案和已能从摘要重建的必保项。
2. 对未回答的目标调用 `reflect`。把新增观察和启用运算都相同的方案归到一起。优先尝试能覆盖更多必保项、更多目标权重的改动，再优先减少新增观察数和启用运算数。
3. 在临时版本里试用一项改动，重新核查所有目标。只有多回答至少一个目标、原有答案的值与类型保持一致、已能重建的必保项仍能重建时，才考虑保留。新增观察和启用运算还必须实际出现在新增答案的支持路径中。
4. 保留后从新版本再次审视。没有收益时撤回这个版本，尝试其他方案。发现冲突或超出适用范围时，撤回本次自动试用的所有版本并暂缓提交答案。

每次采纳都使已回答目标的集合严格扩大，所以采纳次数不会超过开始时未回答的目标数。默认策略 `strategy="greedy"` 在采纳后继续发现新的解释路径，回答全部目标时停止。它不能保证跨多次试用得到全局最少的维度。

### 在一次搜索中复用纯运算

同一个算式可能以中间量和目标两种名称出现，也可能在多个候选版本里反复出现。若 `applies`、`derive` 和 `verify` 都只依赖传入的值，输入相同就得到相同结果，且没有副作用，领域作者可以给对应的 `Operator` 声明 `pure=True`。默认关闭。依赖当前时间、可变状态、外部服务或人工判断的运算应保留默认值。

~~~python
from lantern import Operator, Principle

def make_box_sum():
    basis = Principle("seal", "整数加法", "两区互斥且覆盖全部签收箱",
                      "同一批次", "两区之和等于签收总箱数",
                      "总数与分区明细不一致", "本例仓库封签记录")
    return Operator("sum", (("east", "箱"), ("west", "箱")), ("boxes", "箱"),
                    "两区合计几箱？", basis, sum,
                    lambda v, y: y - v[0] == v[1],
                    applies=lambda v: all(type(n) is int and n >= 0 for n in v),
                    pure=True)
~~~

将返回的运算交给 `Lantern.from_types` 的 `operators` 或 `reserve`。每次 `app.evolve` 或 `session.ask` 独立创建一次临时记录。只有登记运算、字段、输入名称和次序、值的类型及内容都一致才可复用。`True`、`1` 和 `1.0` 分开处理，浮点数还区分正负零。条件不适用、证据不足或核查被拒的结果仍保留原状态。

复用一次运算不会增加证据来源。每个候选仍在自己的路径上检查冲突、确认独立性。提议器仍按原策略工作。摘要重建、精简后的独立复算、下一次提问及普通 `app.run` 都不读取这份临时记录。框架无法自动证明宿主回调满足纯运算约定。

| 指标 | 含义 |
|---|---|
| `outcome.checks` | 实际消耗 `Limits.checks` 的核查次数，含初始版本、所有试用与最终结构复算 |
| `outcome.restore_checks` | 各轮从摘要重建推导时另行执行的规则步骤数，包括折叠链内的步骤 |
| `outcome.total_checks` | 上述两项之和。一次规则步骤计一次，条件、推导和核查回调不再拆开计数 |
| `outcome.reused_checks` | 直接复用的次数，未计入上述三项。分版本可看 `history[i].reused_checks`，逐次可看 `review.reused` |

核查预算用尽后，若下一组能靠已有绑定、现有观察和临时记录完成，框架仍可在本地比较。此时不会为新版本调用绑定函数、读取器或提议器。遇到必须重新核查的步骤会报告 `check_limit`。结构改变后的独立复算必须另有足够预算，不能用临时记录替代。参见[封签对照的计数](AGNES_EXPERIMENT.md#同一运算要核查几次)和[边界测试](test_check_reuse.py)。

### 联合搜索与取舍

当多个目标可能共用维度，且保留名额有限时，可以用 [联合搜索](framework/joint.py) 比较多种组合。所有方案都从同一个初始领域出发。先将初次结构审视中针对未回答目标的猜想合并，新增观察集合和启用运算集合都相同的组合只试一次。候选的预期覆盖范围只决定先试哪组，得分来自实际通过核查的答案。

~~~python
def compare_dimensions(app, task, reader, bind=None, facts=None,
                       max_new_axes=2, max_trials=8, answer_loss=0,
                       limits=Limits()):
    outcome = app.evolve(task, facts, reader=reader, bind=bind, limits=limits,
                         strategy="joint", max_new_axes=max_new_axes,
                         max_trials=max_trials, answer_loss=answer_loss)
    return outcome, outcome.comparison.frontier

def preview(outcome, answer_loss):
    point = outcome.comparison.point_for(answer_loss)
    if point is None:
        return None
    return point.added, point.answered, point.score, point.cost
~~~

选取顺序如下。

1. 保持原有答案和已能重建的必保项，优先使尽可能多的必保目标得到回答。
2. 在满足第一项的方案中，找出已回答目标的最高权重总和。允许的损失 `answer_loss` 默认是 0，单位是目标权重。所有目标等权时，允许损失 1 表示可以少回答一个普通目标。
3. 在未超过允许损失的方案中，选择新增原始维度最少的一组。同样多的维度优先选择得分更高、重新读取新增字段的成本更低、启用备用运算更少的方案。若主动用少量得分换取更少维度，`outcome.stop` 为 `within_loss`。

`joint` 和 `adaptive` 都按上述顺序取舍。`answer_loss` 决定本次选取的领域要回答哪些目标。`Limits.loss` 只管摘要允许少恢复多少权重。两项分别计量，均不会放宽原理核查和来源确认要求。

**为什么要试组合。** 在一个纯结构测试中，A 能回答目标 1、2、3、4，B 能回答 1、2、5，C 能回答 3、4、6。最多保留两个维度时，先选 A 再加任一维度只能回答 5 项。联合搜索能保留 B 和 C，回答全部 6 项。该次比较实际试读了三个维度。

| 最终新增维度数 | 已核查的最佳组合 | 等权得分 |
|---|---|---|
| 0 | 初始领域 | 0 |
| 1 | A | 4 |
| 2 | B、C | 6 |

在这个例子中，`point_for(0)` 返回 B 和 C，`point_for(2)` 返回 A。预览只读取已核查的取舍表，不发起新请求，也不切换当前领域。

| 比较记录 | 含义 |
|---|---|
| `comparison.frontier` | 按新增维度数排列。只保留能提高必保项覆盖或同等必保覆盖下能提高得分的点 |
| `point.added`、`answered`、`protected`、`score` | 实际保留的新增观察名、已回答目标、已回答必保项目数、已回答权重总和 |
| `point.cost`、`activate` | 新增观察按登记成本重新读取一次的总价，以及所需的备用运算。缓存命中不降低这个比较成本 |
| `comparison.observed`、`outcome.spent` | 比较过程中实际读取过的新增字段，以及包含原始字段和失败尝试在内的总读取成本 |
| `comparison.candidates`、`attempted`、`pruned` | 加入候选队列的方案数、实际试用数、因所需新观察已知缺失或读取预算不够而跳过的数量 |
| `comparison.strategy`、`duplicates` | 本次比较方式，以及不同顺序到达同一已通过的结构而跳过的次数 |
| `comparison.selected` | 指向 `outcome.history` 的下标，0 表示保留初始领域。被选版本可能早于最后一次试用 |
| `point.path`、`comparison.selected_path` | 前者是到达该方案依次经过的试用下标，后者是最终选中的路径。保留初始领域或撤回选择时，后者为空元组 |
| `comparison.status`、`optimal` | 搜索停止原因，以及是否在本次有限候选范围内完成取舍。任务已回答时也要单独检查这两项 |

`joint`、`adaptive` 和 `minimal` 完整复核每个试用版本的可用路径。即使两组方案无法同时放进维度上限，只要对同一目标给出矛盾的已核查答案，就撤回整次选择。这时 `outcome.result`、`comparison.selected` 和 `point_for(...)` 都为 `None`。可用 `history[i].conflict` 定位冲突项。其他通过核查但未被选中的版本记为 `alternative`。每次试用的全部猜想可从 `history[i].hypotheses` 查看。

**最优性的范围。** 联合模式只比较初次审视列出的候选改动及其并集，遵守 `max_new_axes`。它不会继续生成依赖后续新发现的猜想。`Limits.search_limit` 限制构造并集的尝试次数，重复和超出维度上限的组合也消耗搜索工作量。`max_trials`、读取和核查预算限制实际试用。比较未完成时 `optimal=False`，即使已经找到能回答全部目标的方案也一样。可同时设置 `simplify=True`，只对最终选中且已解决全部目标的版本做结构精简。

### 多轮审视与回溯

**先得到的答案，会改变下一次能提出的问题。** 在[这组结构测试](test_adaptive.py)里，目标 x 需要两个独立来源。已有一个来源，增加观察 A 或 B 都能核实 x。目标 y 的原有推导依赖 x，须等 x 核实后才可检验。检验失败后，框架才会从登记的运算中提出另一条路径，用 B 和 C 推导 y。

| 先走哪一步 | 核实 x 后还需新增什么才能回答 y | 累计新增数 | 上限为两个时的结果 |
|---|---|---|---|
| A | B 和 C | 3 | 只回答 x |
| B | C，复用已有的 B | 2 | 回答 x 和 y |

在这个设定下，默认策略先选 A，初次联合搜索还看不到 C。多轮搜索保留 B 的分支，即使它在第一步与 A 得分相同、读取更贵，也会在预算允许时重新审视它。最后只保留 B 和 C，探索 A 的成本仍计入 `outcome.spent`。

~~~python
def explore_dimensions(app, task, reader, bind=None, facts=None,
                       max_new_axes=2, max_trials=8, answer_loss=0, limits=Limits()):
    outcome = app.evolve(task, facts, reader=reader, bind=bind, limits=limits,
                         strategy="adaptive", max_new_axes=max_new_axes,
                         max_trials=max_trials, answer_loss=answer_loss)
    steps = [outcome.history[i] for i in outcome.comparison.selected_path]
    return outcome, steps
~~~

每一步试用一条完整猜想，可能同时需要多个观察、备用运算或两条独立证据链。框架按预计能覆盖的必保目标数、目标权重、累计新增观察数和运算数安排先后。只有通过核查、保住原有答案且至少新回答一项的版本才能继续扩展。每条分支的深度因此不超过起初未回答的目标数。

同一组新增观察和启用运算若已通过核查，再经不同顺序到达时可以跳过。观察按角色、单位、对象和同类序号识别。某一步未通过时仍允许从其他父版本到达同一结构，因为新增答案和新增维度的用途取决于从哪里开始。只有选中路径上的步骤会标为 `accepted`。`history[i].added` 记录相对父版本的增量，`point.added`、`cost`、`activate` 记录相对初始领域的累计值。

**搜索边界。** `max_new_axes` 约束整条路径。所有分支共用 `max_trials`、读取预算和核查预算。`Limits.search_limit` 限制本次比较中从各父版本考察的改动总数，重复和超出维度上限的改动也计数。遇到首个完整解后，只要还有候选和预算，仍会继续寻找维度更少的方案并检查分歧。

`comparison.optimal=True` 的范围是已登记原理、这份证据、维度上限和每步都有新增答案的可达路径。若两项改动合在一起才有用，分别尝试都没有收益，可用 `joint` 比较初次候选的并集。预算耗尽时，即使 `outcome.stop` 已是 `resolved`，也可能仍有更省的方案尚未尝试，此时 `comparison.optimal=False`。

### 答全后继续精简

`strategy="minimal"` 用于优化**当前任务最终要依赖的原始观察**。例如两项结果分别由 a+b 和 c 得出。若领域中另有经审核的备用规则允许从 c 直接得到第一项结果，框架可以试用它。只有新推导通过核查，结果一致，独立核实也保住了，才可能把 a、b 从最终证明里移出。数值偶然相同不足以支持这种替换。

~~~python
def minimize_support(app, task, reader=None, facts=None, bind=None,
                     max_new_axes=1, max_trials=8, limits=Limits()):
    out = app.evolve(task, facts, reader=reader, bind=bind, strategy="minimal",
                     max_new_axes=max_new_axes, max_trials=max_trials, limits=limits)
    before = out.history[0].retained
    plan = out.reduction.plan if out.reduction else None
    return out, before, plan.axes if plan else None
~~~

1. `app.reflect(task, result, alternatives=True)` 也检查已有答案的替换路径。只能使用已登记的学科原理、备用运算和它们要求的字段。已知被否决的表达式仍然排除。可以单独调用此接口查看候选，无需读取新材料。
2. 对初次审视产生的候选及其并集逐一试用。各版本共享读数和预算。预计的覆盖和输入数量只影响试用顺序。同一次试用可以同时换掉多条路径，即使分别替换时都不会减少观察数。
3. 保住原答案的值和类型、已有独立核实和必保项的恢复能力。按实际支持路径为各目标联合选证，共用观察只算一次。依次优先满足更多必保目标、获得更高的答案权重、在允许的 `answer_loss` 内减少总观察数。同样的观察数和覆盖得分下，优先保留重读成本更低的证明，再减少新增项和备用运算。
4. 对最终答全的版本自动执行结构精简和复算。若确实需要复算却超出预算，或复算出现冲突，不发布未通过复核的方案。部分结果只提供已答目标的选路记录，`reduction` 为空。

| 要比较什么 | 位置 |
|---|---|
| 搜索期间实际花了多少 | `out.spent`、`out.checks`，包括未采用的试用 |
| 试用了哪些新观察 | `out.comparison.observed`。`max_new_axes` 约束单个候选相对原领域的新增数，试用总成本由 `limits.read_budget` 约束 |
| 原方案和可行候选需要哪些证据 | `out.history[i].retained`、`retained_cost`。第 0 项为原方案，未进入比较的试用没有这两个数值 |
| 最终方案及允许损失下的其他选择 | `out.comparison.frontier` 按全部保留观察数排列。`point.retained` 包括原有与新增的观察，`point.added` 只列所采用的扩展项 |

`minimal` 沿用联合搜索的范围，不递归扩展每个新版本。`comparison.optimal` 仅对给定领域、可用证据、候选范围和新增上限有效。试用或选证枚举未完成会标为假。需要从中间结果递归生成下一批猜想时可用 `adaptive`。只希望从已有路径中精简时用 `app.simplify` 即可。

在[封签合计实验](AGNES_EXPERIMENT.md#答全后能否换一条更短的路径)中，额外读取一项使最终证据从四项减到三项。首次搜索的读取和核查开销反而增加。已算出某个目标时，等待上游核实的竞争路径仍可能推翻它。引擎会保留这些路径所需的中间输入，直到它们可被核查或本轮停止。

#### 只够试一次，先试哪一组

假设 x 和 y 原来都用 a、b 推导，各有一条备用规则可以改用 c。两条备用规则需要分别启用。只看改动部分，三个方案全都只用 c。把未改动目标也算进去，试用顺序便有了依据。

| 启用的备用规则 | x 可以用 | y 可以用 | 保住两个答案最少需要的观察 |
|---|---|---|---|
| 只改 x | a、b 或 c | a、b | a、b |
| 只改 y | a、b | a、b 或 c | a、b |
| 同时改 x 和 y | a、b 或 c | a、b 或 c | c |

最后一列假设各条新推导核查通过且未增加独立核实要求。只改一条时，原有证明仍然可选。此时即使主动用上 c，也省不下 a、b。

`minimal` 在[安排试用](framework/joint.py)时先比较预计覆盖的必保目标数和总权重，再估算全部目标合起来需要多少项原始观察。对每个目标，同时考虑原有的已核实路径和这组改动可能启用的路径。曾被舍弃的证明也参与比较。两条独立证据组成的一对证明按整对计入。观察数量相同时，再比较预计重读成本。未绑定的新观察暂按最低成本 1 估算，排序不会提前调用 `bind`、读取材料或执行领域运算。

**同样精简时，哪条路先走？** 若预计保留项数及重读成本相同，优先选已知缺失项更少、可直接复用的读数更多的组合。连续提问中按字段和同类序号识别沉睡的观察。临时编号 `ask_1` 在不同问题中可能代表不同字段。已有读数省去本次读取，未来的重读成本仍按登记价格计算。复用读数后按当前任务重新核查。

如果某项运算在同一已答目标上曾被否决，且没有受支持的路径用到它，换个输入再用它时，排序先不预期它能节省证据。**这个判断只影响先后。** 新组合仍会在预算允许时接受核查，可能通过，也可能引发冲突并撤回答案。

估算和[跨问题精简](#九多个问题共用一份记忆)共用[证据并集搜索](framework/reduction.py)。估算阶段将 `Limits.search_limit` 按候选组合数平分，预算不足时沿用已找到的组合或逐目标选取的初始估计。构造候选、估算顺序与实际选证分别受限。估计不参与最终评分，也不能证明最优。`max_trials=1` 时可以第一步就试到联合替换，仍要查看 `comparison.status` 和 `comparison.optimal`。

运行 `python -m lantern.agnes_experiment --mode minimal --split-rules` 可[复现独立登记两条备用规则的对照](AGNES_EXPERIMENT.md#只够试一次的封签对照)。[结构测试](test_minimal.py)还对三个目标、两项可替换观察、两种新增上限构成的 98 组小问题独立穷举了所有原始观察子集。

### 选择下一步追问

`outcome.stop` 记录搜索为什么结束。`outcome.follow_up` 单独回答下一步值得补什么证据。即使某条路径没有新增答案，它也可能发现了关键缺口。在[图书调拨实验](AGNES_EXPERIMENT.md#补证实验)中，搜索受维度上限约束，保留了第 1 次试用的答案。第 4 次试用却发现只需补问模板每页行数，就可以继续核查页数。

~~~python
def next_question(outcome):
    plan = outcome.follow_up
    if plan is None:
        return None
    first = plan.questions[0]
    return first.key, first.question, first.status, plan.goals, plan.path
~~~

三种搜索策略都可返回追问。生成追问不调用模型、读取器、绑定函数或领域运算，不改变评分、选中版本、已核查答案或摘要。结果已解决、发生冲突、超出范围、复算失败或主动选择了允许的答案损失时，不追加追问。没有找到合适的证据路径时也返回 `None`，这时可以检查 `stop`、`result.audit` 和结构审视结果。

| 字段 | 如何使用 |
|---|---|
| `plan.trial`、`plan.path` | 证据缺口出现在哪次试用、怎样走到那次试用。初始领域编号为 0，路径为空。可以与最终选中的 `comparison.selected_path` 不同 |
| `plan.goals` | 补齐这组观察后有机会重新核查的目标，实际结论仍取决于新证据与原理检查 |
| `plan.questions` | 按建议顺序排列的观察项。每项有真实绑定名 `key`、问题 `question`、读取成本 `cost` 和状态 `status` |
| `unknown`、`unread` | 前者表示读取器已回答未知。后者表示该项尚未读取，例如同一路径中更早的输入已缺失 |
| `plan.cost`、`plan.complete` | 按登记成本各读一次的合计，以及追问比较是否在限额内完成。模型计费和整次重新求解的开销另计 |

[追问选择算法](framework/followup.py)只使用实际试过、能保住当前答案的版本。它从未取得证据的路径提取缺口，不把被否决的规则或仍在等待前提确认的路径当作问题。要求交叉核实时，只有原始字段互不重叠、已知来源也不重叠的两条路径能形成候选。未知来源在补证后仍需核实。

程序在**同一个版本内**组合各个目标所缺的观察，共用字段只计一次。先比较可能覆盖的必保目标数，再比较目标权重总和，同等覆盖下优先少问、再优先低成本。选好一组后，优先问单独补齐就能让重要目标进入核查的项，再看多目标共用程度和读取成本。

每个目标的证据路径或配对比较受 `Limits.route_limit` 限制。整次追问规划使用一次独立的 `Limits.search_limit` 限额，限制组合次数。比较未完成而已有建议时标记 `complete=False`。即使比较完整，范围也只包括已试用版本中记录到的路径。补证时请用新的 `Task.revision` 在原领域重新执行，以便检查竞争路径。未采纳版本的答案不会自动生效。

### 怎样让不同版本使用同一份证据

一次 `evolve` 固定对象和材料修订号。每个原始问题只读取一次，已知值、引文和来源编号保持一致。未知也会被记住，依赖同一缺失观察的路径可以跳过。不同版本独立推导和核查，不能沿用其他版本的摘要或候选结论。下次调用重新读取材料。

`facts` 只接受初始领域已有的字段。新增问题交给 `reader(task, axis)` 读取。可选的 `bind(request)` 返回 `Axis`，用来指定实际字段名、问法和成本。框架用角色、单位、对象和同类输入的序号 `request.ordinal` 区分观察项。即使不同报告都使用 `ask_1`，也不会因此混用不同角色的值。一个观察项只绑定一次，多个观察项不能绑定到同一个名称。

| 约束 | 作用范围 |
|---|---|
| `max_trials` | 默认最多试用 8 次，不含第一次运行原领域。设为 0 时只运行原领域 |
| `max_new_axes` | 最终保留的领域相对初始领域最多增加多少原始观察。默认不限，设为 0 仍可启用只用旧字段的备用运算 |
| `Limits.read_budget`、`Limits.checks` | 整次调用共用。失败尝试消耗的预算不会退回，重复使用原始读数不再收费，重新核查候选会计数 |
| `Limits.rounds`、`route_limit`、`search_limit` | 每次推导、路径展开及搜索仍遵循各自的上限 |

### 如何读取结果

- `outcome.stop` 说明整个过程为何停止。`resolved` 表示已回答全部目标，`no_gain` 表示未找到可保留的改动，`trial_limit` 和 `axis_limit` 表示相应上限阻止继续试用。其他原因沿用推导或结构审视的状态。
- `outcome.app` 是保留的领域，`outcome.result` 是它自己的运行结果，可能只覆盖部分目标。若遇到 `conflict` 或 `outside`，返回原始领域和 `None`。每个试用版本有独立版本号，后续请用保留的领域读取对应摘要。
- `outcome.history` 第一项记录原领域，后续每项列出猜想、实际新增字段、回答增减、核查和读取开销、是否采纳。`score` 是当次已回答目标的总权重。摘要能重建多少目标另看 `selection`。
- `outcome.spent` 和 `outcome.checks` 包括所有尝试。`outcome.result.spent` 只计算保留版本当次新消耗的读取成本。`cycle.reused` 列出沿用的原始读数。`outcome.to_dict()` 只导出决策记录，不含原文、观测值、答案或回调。

## 五、可恢复的结构精简

**一个维度可以在计算时出现，算完以后退出。** [结构精简](framework/reduction.py)决定当前任务需要启用哪些观察、保留哪些推导路径、哪些中间量可以在一次局部计算中用完。[摘要精简](framework/retention.py)另行决定为下次追问保存哪些值。两种精简可以同时使用。

~~~python
def simplify_task(app, task, facts=None, reader=None, limits=Limits()):
    short = app.simplify(task, facts, reader=reader, limits=limits)
    return short, short.to_dict()

def grow_then_simplify(app, task, reader, limits=Limits()):
    outcome = app.evolve(task, reader=reader, limits=limits, simplify=True)
    return outcome, outcome.reduction
~~~

第一种用法从当前领域出发。第二种先试用新维度，所有目标都得到回答后再精简。默认的 `evolve` 保持原有行为。启用结构精简时，框架会完整复核可用路径，即使传入了 `review="available"`。初次核查和精简复查共用读取与核查预算，复查只用本次已经读取的原始证据。

### 哪些维度可以退出

1. **先保留回答能力。** 所有目标都必须有本次观察支持的推导。已经取得两条来源不重叠的支持路径时，精简后仍要保留这样一对路径。这条约束也保护原本没有强制核实、但本次已经获得交叉核实的目标。
2. **联合选路。** 对所有目标一起选路径，共用观察只计一次。依次最小化不同原始字段数、读取总成本、中间维度数和规则数。各目标分别选择最短路径，有时会错过能供多个目标共用的观察。
3. **折叠中间量。** 在选中的结构里，只有一个产生它的规则、一个使用它的规则的中间量，可以放进同一个计算步骤中。原始观察、任务目标、共享节点和需要交叉核实的目标别名保持可见。每条原始规则的适用条件、推导和核查仍逐项执行，前提失败时下游立即停止。
4. **独立重算。** 不读取旧摘要、旧候选值或模型结论。用选中的原始读数重新执行精简结构，核对每个目标的值、类型和原有的来源核实要求。不同版本使用各自的摘要。

假设推导为 `a → u → v → x`，只问 `x` 时，`u` 和 `v` 可以只在本次计算内部出现。如果另一条路径还要用 `u` 来求 `y`，两个目标共同求解时会保留这个交叉点。后来直接问 `v`，框架可以重新展开原来的推导。

### 如何查看和恢复

| 接口 | 含义 |
|---|---|
| `short.status` | `reduced` 表示精简并通过复查，`unchanged` 表示无需改动。没有可用方案时 `short.plan` 为 `None`，查看停止原因 |
| `short.plan.axes`、`cost` | 为本次目标选中的原始字段，以及完整读取这些字段的成本 |
| `short.plan.routes`、`confirmed` | 选中的原始路径和保留双来源核实的目标 |
| `short.plan.folded`、`blocks` | 被折叠的中间量，以及每个计算步骤所含的原始规则和学科原理 |
| `short.plan.dormant_axes`、`dormant_rules` | 本次暂时停用的字段和规则 |
| `short.run(task, facts, reader=reader)` | 执行新一轮观察。需要原有推导时自动恢复 |
| `short.reopen(task, short.result.memory)` | 摘要存在时，按对应版本重建。精简版摘要限原任务与原材料版本使用 |
| `short.restore()` | 返回原来的完整领域，包括未启用的备用运算。自动试用后精简时返回试用成功的领域 |

换目标、对象、材料修订号或核实要求，提交停用字段，或者指定模型提议器，都会启用完整领域。存在其他竞争路径且使用读取器时，默认也会恢复全部路径。显式使用 `Limits(review="available")` 可以先走精简路径。只用手头材料就能核查的竞争路径仍会得到检查。如果精简路径缺证或无法核实，框架会在剩余预算内尝试原有路径，原始读数不重复收费。

`short.spent`、`short.checks` 和 `short.restore_checks` 分别报告本次精简的读取成本、预算内核查和摘要重建次数。接在 `evolve` 后面时，`outcome.total_checks` 统计全程，`outcome.reduction` 只单列精简复查的增量。若复查预算不足，`minimal` 撤回选择，其他策略可保留完整领域的结果，精简方案不予发布。遇到冲突或重算值不一致时暂缓提交。

`plan.evaluated` 记录比较过的组合数。来源配对和路径组合分别受 `route_limit`、`search_limit` 限制。超出比较预算时，`optimal=False` 表示选中的可行方案尚未证明最优。即便搜索完整，结论也仅针对本次证据支持的推导路径。完整领域保留在内存中以便重新展开。`short.to_dict()` 只导出结构和运行统计，不含材料原文、答案、来源编号或函数，不能单独替代完整领域。

## 六、摘要精简与停止条件

令 S 是保留的维度集合，C(S) 是从 S 出发，沿已经通过核查的规则可以恢复的全部维度。对目标集 G 和正整数权重 w，评分为

~~~text
score(S) = ∑ w(g)    其中 g 属于 G 与 C(S) 的交集
~~~

先要求必保项都能恢复，在容量内求最高分。再从达到最高分减去允许损失的方案中选维度最少的一个。同等规模优先保留更高得分。默认目标等权，允许损失为零。此处得分衡量能重建哪些已得到的结果，不能解释为真实世界中的正确率。

- **推导过程中**，后续交叉仍要使用的中间维度也被临时保护。工作内存可以超过最终摘要的容量。
- **到达终点时**，`capacity` 限制保留的值的个数。规则编号、引文、日志和字节长度另计。允许丢失时，本轮得到的 `answers` 可能多于下次能恢复的答案，差额可见 `cycles[-1].selection.missing`。
- **搜索有上限**，`search_limit` 限制每轮考察的候选子集数。若 `selection.optimal` 为假，只能保证返回方案实际重建过。即使为真，最优性也只涵盖本轮可用值和已通过的规则。
- **读取与核查分开计量**，`read_budget` 按 `Axis.cost` 计费，向读取器询问后得到未知也计费。`checks` 限制新候选核查次数，摘要重放另算。`route_limit` 默认 4096，分别限制路径展开的工作量与单轮联合选路的穷举组合数。前者超限会停止，后者超限会切换到有明确标记的逐项选择。

| 状态 | 含义 |
|---|---|
| `resolved` | 请求的目标均有当前规则支持的答案。另查摘要实际保留了哪些答案 |
| `needs_evidence` | 还有缺失的原始信息，见 `needs` |
| `needs_confirmation` | 有暂定值，尚无两条来源不重叠的支持路径 |
| `no_candidate` | 无可继续推导的候选，检查 `gaps`、被拒、未核实或未提出的路径 |
| `route_limit` | 路径展开未完成，停止本次推导，不用不完整的路径表作答 |
| `conflict` / `outside` | 证据冲突或超出范围，不输出结论和摘要 |
| `read_limit` / `check_limit` / `round_limit` | 对应资源耗尽，先查 `missing` 和本轮记录 |
| `capacity` / `search_limit` | 当前无法保证必保项，拒绝导出有缺口的摘要 |

## 七、AI 接口和证据边界

### Agnes 模型配置

[Agnes 客户端](framework/agnes.py) 使用中国站 `https://api.agnes-ai.cn/v1`，默认模型为 `agnes-3.0-flash`。模型请求使用 `/chat/completions`，不跟随重定向。接口与密钥管理可查阅 [Agnes 官方说明](https://agnes-ai.cn/zh-Hans/docs/faqs)。

[实调记录](AGNES_EXPERIMENT.md)对比了模型直接回答、只提取证据和额外参与规则排序。运行 `python -m lantern.agnes_experiment` 默认离线回放。需要用合成材料重新实调时，`--mode evidence` 调用模型直接作答并提取读数，`--mode rank` 只对留存读数调用排序。请求上限和失败记录见[复现说明](AGNES_EXPERIMENT.md#复现)。

在本机 Windows 终端进入项目根目录。以下命令分别用于查看模型、检查默认模型，以及临时指定另一个模型自检。自检使用人工构造的标记与复制规则，正常情况下向模型发送两次短请求，不会读取项目材料。

~~~powershell
& 'D:/Python312/python.exe' -m lantern.agnes models
& 'D:/Python312/python.exe' -m lantern.agnes check
& 'D:/Python312/python.exe' -m lantern.agnes check --model agnes-3.0-pro
~~~

首次配置或更换密钥时，运行 `python -m lantern.agnes configure`，在隐藏输入提示中粘贴密钥。通过模型列表鉴权后，程序使用当前 Windows 账户的 DPAPI 加密并保存到项目的 `.lantern/agnes.key.dpapi`。Git 忽略整个 `.lantern/` 目录。切换 Windows 账户或电脑时需要重新配置。运行时也可以使用 `AGNES_API_KEY` 环境变量，它优先于本地密钥文件。`AGNES_MODEL` 可覆盖默认模型，调用时显式传入的 `model` 优先级最高。

~~~python
from lantern.framework import AgnesClient

def run_with_agnes(app, task, documents, parsers=None, model=None):
    client = AgnesClient(model=model)
    adapters = client.adapters(task, documents, parsers=parsers)
    return app.run(task, **adapters)
~~~

只有显式使用这些适配器才会把任务传给服务。每次观察请求会发送传入的整组 `documents`，请只传允许交给该服务的材料。规则提议请求包含目标、候选原理和必要的输入值。若只需要模型提出规则，可在 `app.run` 中提供本地 `facts` 和 `proposer=ModelProposer(AgnesClient())`，省去从原文提取信息的请求。引文定位、规则计算、证据核查和最终取舍均在本地执行。

### 接入其他模型

~~~python
from lantern.framework import TextReader, ModelProposer

def run_with_model(app, task, documents, call, parsers=None, memory=None):
    reader = TextReader(task, documents, call, parsers=parsers)
    return app.run(task, reader=reader, proposer=ModelProposer(call), memory=memory)
~~~

`call` 接收可序列化的字典，返回解析后的 JSON 对象。两个适配器可分开使用。若没有提议器，程序直接使用各原理中登记的预期与反驳条件。默认没有外部调用。

- `observe` 请求包括当前问题和该对象的材料。返回 `axis、status、source、quote、value`。已知值必须是引文中的原文片段，引文必须在对应材料内。可按字段登记本地解析函数，转换数字或布尔值。引文存在只能证明可定位，语义是否支持结论需要另行核查。
- `propose` 请求带目标、交叉核实要求、已就绪规则和它们需要的值。返回 `proposals` 数组，每项有 `rule、question、prediction、refutation`。模型能决定优先顺序。首次完全不提议且没有其他支持时，引擎会停下。已有提议或答案时，漏选的就绪规则会按登记依据补查，见 `cycle.cross_checks`。模型不能直接写入结论、改写原理或执行生成的代码。核查通过只针对规则计算出的值，提议中的自然语言仍是猜想。

### 什么时候需要模型提议

| 接入方式 | 模型做什么 | 收到空提议时 |
|---|---|---|
| 只提供 `reader` | 按问题从材料中摘录证据 | 不请求规则提议，按本地登记规则核查 |
| 提供 `proposer`，默认 `Limits(proposal_policy="propose")` | 只要有就绪规则就请模型提议 | 在没有既有支持的首轮停止，保留待核查状态 |
| 提供 `proposer`，使用 `Limits(proposal_policy="rank")` | 只在同时有多个就绪规则时排列优先顺序 | 按本地登记顺序继续核查，所有补查的编号列入 `cycle.cross_checks` |

~~~python
def rank_ready_rules(app, task, reader, call, bind=None):
    return app.evolve(task, reader=reader, bind=bind, proposer=ModelProposer(call),
                      strategy="adaptive", limits=Limits(proposal_policy="rank"))
~~~

两种提议策略都要求模型逐字返回可用的规则编号。空列表是合法响应，错误格式、未知编号或重复规则会报错。排序只影响就绪规则的核查顺序，不能改变确认条件、原理或输入。实验程序使用的 `answer` 请求可让 Agnes 直接给出 JSON 对照答案，框架不会把它用作证据或候选规则。

## 八、摘要与下一次追问

`result.memory` 只保存版本、对象、材料修订号、保留下来的值和必要的规则编号。`app.reopen(task, memory)` 能独立重建可恢复的内容。传入新的目标后，`app.run(next_task, memory=memory, reader=...)` 会优先复用这些内容。已经删除的原始信息只能回查来源。不能仅凭旧摘要反推出任意新答案。

只加载可信宿主保存的摘要。规则、单位或解释发生变化时更换 `version`，材料变化时更换 `revision` 并重新观察。版本检查不会自动发现未声明的变化。审计记录可能含原文，保存和传递时应与摘要分开。

### 维度的沉睡与唤醒

**活跃与否取决于正在回答的问题。** 一个观察可以同时支持多个目标。换问题后，旧目标与这个观察的关联可以暂时退出，即使新问题仍在使用同一观察。

在同一对象和材料版本上连续提问时，使用 [`app.session()`](framework/session.py)。下面的函数先问 A，再问 B，最后回到 A。第二、三问的读取预算为零，适合检查先前取得的证据是否够用。正常使用时可以按需设置每轮预算。

~~~python
def switch_goals(app, first, second, reader, bind=None):
    session = app.session(reader=reader, bind=bind)
    a = session.ask(first)
    b = session.ask(second, limits=Limits(read_budget=0))
    again = session.ask(first, limits=Limits(read_budget=0))
    return a, b, again
~~~

每次 `session.ask` 返回一个 `Evolution`。默认使用 `adaptive` 并执行结构精简。普通 `app.evolve` 仍默认使用 `greedy`，每次独立运行。连续提问从原领域重新搜索，`max_new_axes` 相对原领域计数，`max_trials`、读取和核查预算按当轮计量。

**跨问题保留什么**

1. 原始观察按同一对象和修订号保存，包括未选分支中取得的读数、引文、来源和未知状态。按字段角色、单位、对象范围与同类序号保持绑定稳定。临时名称 `ask_1` 不承担跨问题识别。
2. 已通过核查和结构精简的路径按目标记录输入与运算顺序。相同目标再出现时，`adaptive` 和 `greedy` 在预计覆盖、维度数和启用运算数相同的候选之间优先尝试先前支持该目标的路径，其次优先尝试已有读数的路径。历史记录只影响先后，不计入答案得分。
3. 每轮从登记的领域知识重新生成可用路径，按需要取回读数，重新执行适用条件、推导、来源独立性检查与冲突检查。上一轮的结论、摘要和模型回复不能直接充当本轮证明。切换目标时只保留当前任务的推导结构，保存在会话中的原始观察仍然占用内存。

**如何读取 `outcome.focus`**

| 字段 | 含义 |
|---|---|
| `by_goal` | 每个当前目标最终保留了哪些原始观察。具体运算见 `outcome.reduction.plan.routes` |
| `dormant_by_goal` | 曾经支持某个目标、本轮没有用于该目标的观察。它们仍可能在另一个目标中活跃 |
| `active`、`dormant` | 当前保留的全部原始观察，以及会话已知但当前没有保留在证明中的观察 |
| `awakened`、`slept` | 相比上一次取得有效精简方案，哪些旧读数重新活跃、哪些退出了当前证明。首次读取的维度不计为唤醒 |
| `read`、`reused` | 当轮各次试用中新取得的观察、从先前问题复用的观察。竞争路径也会参与核查，因此复用过的观察仍可能进入 `dormant` |
| `unknown` | 会话中已询问但尚无读数的观察。缺证与沉睡分开记录，具体追问见 `outcome.follow_up` |

只有取得有效精简方案时才返回 `focus`。若某轮未解决问题，已经取得的原始读数仍可供后续问题使用。若发生冲突、超出范围或精简复算不一致，会话清空原始读数与历史关联。更换领域版本、对象或材料修订号时应创建新会话。读取器对同一原始问题的解释须在该范围内保持一致，不应随目标改变。

会话仅在内存中保留信息。`outcome.to_dict()` 中的 `focus` 只导出维度名和目标关联。如果原材料不允许跨问题留存，请使用独立的 `app.run` 或 `app.evolve`。可在[同一份材料换问题](AGNES_EXPERIMENT.md#同一份材料换问题)查看实测数字、读取开销和重新核查次数。

## 九、多个问题共用一份记忆

**给定将来还要回答的几个问题，最少需要保留哪些原始观察？** 在连续提问后调用 [`session.distill()`](framework/distillation.py)。它会从本次会话的原始观察中重新挑选，生成可以单独复算的 `Distillation`。原会话保持原样。

假设同一来源里有三项总数 a、b、c，也有两项明细 u、v。本轮的三个目标分别可以从相应总数直接读出，也都可以按领域规则用 u 和 v 合算得到。每次只问一个目标，保留一项总数更省。把三道题一起考虑，两项明细就能替代三项总数。两项明细单独拿出来都无法回答其中任何一题。这里要求各条规则独立通过核查，单凭数值相等不能互换证据。

### 使用与复算

~~~python
def keep_questions(session, first, second, max_axes):
    saved = session.distill(first, second, max_axes=max_axes)
    if saved.status != "ready":
        return saved.to_dict(), (), ()
    answers = tuple(saved.replay(t) for t in saved.questions)
    effects = tuple(saved.without(k) for k in saved.axes)
    return saved.to_dict(), answers, effects
~~~

- `session.distill()` 默认覆盖历次取得有效精简方案的任务。相同任务只计一次。传入一个或多个 `Task` 时，改为只保障这些问题。可以加入此前没问过的目标，前提是领域已支持它，已有读数也足够。
- `saved.replay(task)` 只接受本次核查的完整任务，目标、核实条件、对象和修订号都要相符。返回普通 `Result`，会重新执行运算和证据核查。要增加问题，回到原会话重新选证。修订过的材料需开启新会话。
- `saved.without(axis)` 临时遮住一条保留的观察，对整组任务复算。`status == "tested"` 时，`lost` 列出已无支持路径的目标，`unconfirmed` 列出仍有路径、但失去独立核实的目标。一个目标在多题中受影响时，失去全部路径优先报告。核查中断时不发布部分判断。测试结束后原记忆不变。

### 如何选择

1. 合并原领域与会话中实际观察过的字段，沿用已登记的运算和在成功任务中启用的备用运算。用全部已知读数逐题复核。曾经被舍弃的分支也可以贡献读数。发现矛盾便停止生成。
2. 每个目标列出所有已核查的支持路径。曾经取得两处独立来源支持的目标，仍须有来源互不重叠的一对路径。多个目标如果共享同一项原始观察，只计一次。
3. 按目标逐步合并这些候选观察集合。相同的集合只保留一份。先最小化观察项数，再比较各项读取成本之和，最后用领域中的登记顺序确定平局。`cost` 表示从头重读这些项的成本。当前操作不读新材料。
4. 切断外部读取器、模型、旧答案和原会话。仅用选出的原始观察重新推导每个任务，比较答案的值和类型，并检查独立核实是否仍成立。复算不通过就不生成可用记忆。

`max_axes` 限制原始观察数。`Limits.capacity` 和 `loss` 管理普通答案摘要，联合选证时不采用它们，所有指定问题都需保住。`Limits.checks` 由本次完整复核与精简后复算共同使用。`replay` 和每次 `without` 各有一份新的核查预算。`route_limit` 限制路径与独立证据对的枚举，`search_limit` 限制候选集合合并次数。`evaluated` 记录后者实际发生了多少次。

| 返回状态 | 如何理解 |
|---|---|
| `ready` | 每个任务都已复算通过。只有 `optimal` 为真时，才在本次可用证据和规则范围内确认最小 |
| `capacity` | 完整比较后确认给定项数装不下满足要求的方案 |
| `search_limit` | 搜索尚未完成，暂未找到符合项数限制的方案。不能由此断言容量不足 |
| `empty` | 尚无可用会话，或默认列表里没有通过结构精简的问题 |
| 其他状态 | 可能缺证、核查预算不足、规则组合超限、发现冲突或复算不一致。没有可复算的精简记忆 |

`saved.axes` 和 `saved.omitted` 分别列出保留和省略的已知观察名。`to_dict()` 只导出报告，不导出可复算的数据。独立记忆在内存中持有选中的原始读数、来源和引文，还需要已登记的领域规则。复算得到的 `Result` 可含原文。原会话仍在时仍占用原有内存。最小项数不代表最少字节数，也不能保证可以回答任意新问题。

[实调与移除实验](AGNES_EXPERIMENT.md#几个问题一起保留哪些证据可以省)展示了为什么“实收多少”和“签收簿上写了多少”即使答案相同，也需要不同的证据。

## 离线测试

从仓库根目录运行 `python -m unittest discover -s lantern -t . -p "test_*.py"`。回放测试使用保存在 Markdown 中的合成材料读数。此前的专用搜索和实验模块保留为独立能力，主循环不依赖它们的结果。

- 规则与核查覆盖[框架](test_framework.py)、[选路](test_inquiry.py)、[结构审视](test_reflection.py)和[纯运算复用](test_check_reuse.py)。
- 迭代策略覆盖[自动试用](test_evolution.py)、[联合搜索](test_joint.py)、[多轮审视](test_adaptive.py)、[路径替换](test_minimal.py)和[追问选择](test_followup.py)。
- 记忆与复算覆盖[连续提问](test_session.py)、[跨问题精简](test_distillation.py)和[结构精简](test_reduction.py)。
- 模型接口覆盖[接入](test_agnes.py)和[实调回放](test_agnes_experiment.py)。
