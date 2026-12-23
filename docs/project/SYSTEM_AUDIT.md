# Lantern 系统复审

[当前路线与验收条件](ROADMAP.md)

## 2026-12-23 · CLIS 贡献和投影内试算复用

当前工作区通过 Python 793 项、Node 70 项。[普通规则与 CLIS 的对照](../../lantern/tests/knowledge/test_clis_contribution.py)中，270 对同条件投影的状态、答案、冲突位置、实读和费用一致。另 2 对类型替换改变了复核提问，4 对情境测试与人工正确筛选一致。

[6,144 次合成投影](../research/axes/CLIS_CONTRIBUTION.md)按读取预算分别比较了完整条件、隐藏证明路径、收紧试算额度和收紧后复用四种情况。预算为 5 时，保留证明路径比只给风险标志多查实 32 组冲突。1,536 对宽松参照与复用结果逐项一致，后者减少 2,608 次新试算。证明路径也能由普通规则提供。未测真实模型的定位错误能力、总延迟或内存收益。

## 2026-12-23 · 反例与预算内追问

当前工作区通过 Python 783 项、Node 70 项。[单轴替换](../../lantern/tests/knowledge/test_next_question_oracle.py)独立核对 8,000 组排序，另测大整数费用平分。[逐棵枚举追问树](../../lantern/tests/knowledge/test_question_budget_oracle.py)核对 10,881 组小表和限制。复审发现，原先试算、缓存能区分带符号的浮点零，内核却合并了两者，导致取符号的规则随读取顺序返回相反的已决值。现已统一比较逻辑，[回归](../../lantern/tests/knowledge/test_stopping.py)覆盖两种顺序和两种复核模式。

[四种策略对照](../research/axes/CLIS_QUESTIONING.md)两次各运行 6,144 次合成投影，统计一致。预算为 5 时，预算内追问比原路径少 96 组未决，多 40 个读取单位和 3,408 次本地复算。预算为 7 时，读取费用从 2,480 降至 2,080。没有将假设冲突作为实证报告。预算预测不含下一轮的复算额度，可能高估完成量。该策略须由 Python 宿主显式启用，DSH 仅更新通用提示，未测真实模型收益。

## 2026-12-23 · 有条件停止与中间量冲突

当前工作区通过 Python 769 项、Node 70 项。[停止检查](../research/axes/CLIS_STOPPING.md)由 Python 宿主显式启用。[独立枚举](../../lantern/tests/knowledge/test_stopping_oracle.py)的 324 组双路径任务与完整复核逐组一致，检出全部 72 组冲突，96 组省去一次读取。另有两项回归覆盖必查项和动态来源改变读取顺序后才暴露的中间量冲突。

[同条件重跑](../../lantern/tests/knowledge/test_stopping.py)上一轮提前停止的 16 组任务，固定顺序和动态顺序的答案差异从 8 组降至 0 组。其中 8 组预算不足，均保留待查项。模拟宿主回调验证本地试算不会增加模型调用。此结论依赖宿主提供的取值约束和可重复试算的规则，尚无真实模型的准确率或成本收益数据。

## 2026-12-23 · 取证中的动态重规划

当前工作区全量回归通过 Python 753 项、Node 70 项，含本机 DSH 提示装配和本地子进程。[独立枚举](../../lantern/tests/knowledge/test_replanning_oracle.py)核对 4,536 组剩余状态。已读读数只免去新增费用，仍参与原件和关系依赖核对。[投影回归](../../lantern/tests/knowledge/test_replanning.py)检查多目标部分不可达、共用输入、来源变化、质量门槛、预算不足、条件未通过、冲突停止和修订追溯。

[32 组合成对照](../research/axes/CLIS_SELECTION.md)发现，允许提前停止的 16 组均少花一个读取单位，其中 8 组改变了答案。没有独立真值，无法据此计算准确率。完整复核的 16 组中，两种次序都在预算不足时保留待查项，在预算充足时识别相同的冲突。动态模式由 Python 宿主显式启用。DSH 侧更新了通用提示，未验证真实模型的自主决策效果。

## 2026-12-23 · CLIS 取证前选轴

本次工作区全量回归通过 Python 739 项、Node 70 项。[选轴回归](../../lantern/tests/knowledge/test_planning.py)以直接枚举核对 1,056 组预算方案，另用 77 次合成投影核对正常与单项撤回后的支持情况。覆盖成本、质量门槛、过期计划、来源偏差、规则失效和冲突。[内核测试](../../lantern/tests/kernel/test_inquiry.py)核对多目标共用读数的计费，以及联合枚举和贪心调度的预算优先级。

在[三路径对照](../research/axes/CLIS_SELECTION.md)中，完整复核改变了读取顺序，总支出仍为 5。只给 4 个费用单位时，两条建议路径已能一致推断，但原定复核仍未完成，系统保留 `read_limit`。允许提前停止时，撤回首条路径可能改变答案。当前建议须由 Python 宿主显式采用，DSH 只验证了提示装配和本地调用。尚无独立模型收益数据。

## 2026-12-23 · CLIS 最小闭环

基于 `bce8108` 的工作区通过 Python 725 项、Node 70 项。[知识层回归](../../lantern/tests/knowledge/test_clis.py)覆盖候选确认、版本、投影、来源和修订。[合成演示](../../lantern/examples/clis_demo.py)默认仅预览。交互入口拒绝管道代签，取消初次确认不会生成归档。

相同合成材料下，初版采信甲表得到 0，模拟复测为 1。测试中的模拟复核通道确认修订后，三表多数规则给出 1，旧版判断仍可查。另有两条路径共同依赖 `final@1` 的对照，以及没有共同边却共用读数或原件的对照。[两层自照](../theory/CLIS.md)能指出这些依赖，不能据此认定某条边错误。

回归还发现同一复测记录曾可用于修改关系和验证新版。现将修订依据与原件编号附在受影响的关系版本上。跨两次修订后，首次使用的记录和已知副本仍不能作为独立验算材料。其他关系不会因此继承无关来源。

验证覆盖既有投影内核、模拟模型回调、本机 DSH 装配与本地子进程。没有真实模型或人工复核的效果数据，没有向生产知识库写入。当前 JSON 归档用于审计，不能载入后直接取得批准状态。

## 2026-12-22 · 基线 `e47c423` 后的执行结果

Python 全量测试通过 706 项，较复审时新增 95 项。Node 通过 64 项，含本机 DSH 组装和本地子进程调用。`compileall`、`git diff --check`、两份双预算文档示例和[插件内的协作复核、按需精简与递归组合示例](../guides/PLUGIN.md)通过。以下结果对应工作区代码，基线反例保留在下方。

| 路线 | 已实现和实际验证 | 仍需注意 |
| --- | --- | --- |
| 1 · 证据 | [投影来源](../../lantern/framework/agents/projection_proof.py)区分独立调用与重试，按每个目标的受支持路径记录依赖。[跨进程回归](../../lantern/tests/agents/test_projection_provenance.py)覆盖编号、重复投递、值篡改、修订、蒸馏结果摘要 | `evidence` 只登记来源声明，统一降为待复核。摘要无法证明来源可信，v1 蒸馏记录需重新生成 |
| 2 · 分区 | [验证回归](../../lantern/tests/evaluation/test_partition_identity.py)覆盖缺表、字符串开关、双表同源、分区换版、编号交集。关系投影保留分区，条件读取统一要求整数 0 或 1 | 只传来源名的完整表标记为 `declared_sources`。编号可比性、来源及抽样过程由材料提供方负责 |
| 3 · DSH | 原始 UTF-8 字节、中文嵌套模型回包、坏行恢复均通过。安装目录中的插件用替身模型加载 8 个工具，1 次观察得到“已完成”，重复索引只计 1 个来源 | 当前真实模型未连通，下方单独记录 |
| 4 · 动态骨架 | [候选生命周期测试](../../lantern/tests/operations/test_operation_lifecycle.py)覆盖登记表约束、必保目标回归、休眠、跨进程唤醒、旧审批失效、两级继承与撤回。见[可运行示例](../guides/OPERATION_LIFECYCLE.md) | 保护范围仅限宿主列出的初始目标。目录由本地代码登记，外部依据与材料来源仍需人工核实 |
| 5 · 对照 | [实验矩阵](../../lantern/tests/evaluation/test_experiment_matrix.py)已支持分区样本核验、结算前摘要与逐样本参考状态检查。[按需精简](../research/projection/PROJECTION_STUDY.md)在 7,374 条记录中保留全部双路径判断，减少 2,266 次读取 | 拟合、校准、验证同源。未衡量真实模型收益。已保留的复核判断本身仍可能有错 |
| 6 · 单进程协作 | [复核](../../lantern/tests/agents/test_coordination.py)和[二次投影](../../lantern/tests/agents/test_cooperative_projection.py)覆盖分角色观察、跨进程提交、暂停、撤回、冲突、预算和重传。六组对照显示同等输入下单角色与双角色并列 | 汇聚在 Python 进程内完成，需要本地可信读取器。没有自动调度多个模型，保留单 Agent 默认路径 |

### 目录、理论与共同前提

[目录检查](../../lantern/tests/test_layout.py)覆盖模块分层、依赖方向、历史入口、研究材料与文档导航。研究程序与运行时分开，九份已有版本记录的协议逐份与基线核对，另由测试核对代码引用的协议摘要。Python 安装包在独立目录验证新旧入口和离线回放。DSH 发行清单仅包含运行文件、配置与说明。

[理论篇](../theory/FOUNDATIONS.md)提出换目标后的补充信息下界。[6,561 组小规模穷举](../../dsh/tests/axis-summary.test.mjs)中，所需补充符号数与逐一试编码的结果相同。该下界不代表真实读取成本。

[共同前提](../research/axes/SHARED_PREMISES.md)的 2,040 次相容性核对通过。已安装的 DSH 在三种工具范围下正确装配通用提示。新一轮首题在网关连接阶段收到 `ECONNREFUSED`，本轮没有获得真实模型结果。

[多因并存](../research/axes/PARTIAL_IDENTIFICATION.md)已核对 2,048 组有限情形和 333 条企鹅记录。Codex 通过 Python 宿主接口取得四项读数，本机 DSH 日志组件回放核对了被截断的结果。新提示已装入本机 DSH，独立的 `--live` 首题仍然连接失败。正式插件只更新了通用提示，集合计算与回包核对留在研究端。

[动态选轴](../research/axes/ADAPTIVE_AXES.md)对 2,048 组有限问题分别使用两套成本，与独立枚举一致。等成本时，24 组最坏读取数下降，672 组仅平均数下降，其余 1,352 组持平。测试改用 DSH 的本地子进程实现，补上只组装系统提示无法发现的启动问题。交互式 Codex 回调通过 8 次投影核对了 7 条读数与 1 次缺页。独立 DSH 会话仍在进入工具前连接失败，无法据此判定宿主自主选轴效果。

[首选证据缺失后改道](../research/axes/EVIDENCE_RECOVERY.md)核对 6,586 个预算方案、33,716 条路径。允许部分恢复时保留全部仍有可能的组合。核准日志缺失且总预算为三次时，18 组中 10 组恢复真值，8 组仍有分歧。Codex 交互回调完成七次取证，验证了撤回前提后的重算与未完成核查的保留。DSH 独立会话首题连接失败，正式插件只更新通用提示。

### 递归组合与跨层依赖

[数学论证](../research/projection/PROJECTION_COMPOSITION.md)给出局部摘要下界和有效轴判据。[组合回归](../../lantern/tests/projection/test_projection_network.py)检查全部三位二值函数、共享输入、冲突、撤回和预算恢复。[成本回归](../../lantern/tests/projection/test_projection_planning.py)用独立的全局求解器核对分块成本，也包含跨块相关性反例。

[分层对照](../research/projection/COMPOSITION_STUDY.md)的默认策略比上轮整表策略多读 1,194 次。第二次对照加入[独立分布下的局部计划](../research/projection/PROJECTION_COST.md)，共读 41,946 次，比整表策略少 32 次。两种策略均保留 7,374 条记录的双路径判断。逐条下界属于事后复查，仍有 16 种数据集与输入组合未达到该下界。编译规模可能随轴序指数增长。

### 固定精简与按需精简

在 `93febd7` 后使用仓库三组原始训练和测试文件，先固定[协议](../../lantern/studies/protocols/PROJECTION_STUDY_PROTOCOL.md)，再逐一检查各组 64 种完整组合和去重后的测试材料。四种正式策略均保留两条路径的判断。仅按校准时见过的分支提早停止，最终预测虽然相同，仍改变了 28 条记录的判断，包括 9 次误报冲突。

[运行与结果](../research/projection/PROJECTION_STUDY.md)分别列出第一次判断、增加复核、按需停问与事后选证。独立进程重跑和遍历全部测试行的会话分步执行均与冻结结果相符。[条件表回归](../../lantern/tests/projection/test_projection_table.py)另外覆盖成本、预算、来源变化、跨路径证据冲突、清空证据后重建会话和未见分支。

### 动态骨架的反例与恢复

在 `aa39073` 的基础上，给同一份拟合和验证材料各设置一个新目标与一个已有报表目标。新运算在两个分区各新增 1 个正确答案。未设置保护时通过试用。声明报表目标必须保留后，验证材料中的报表值与新推导冲突，结果转为 `dormant`，留下 `protected_regression` 和样本摘要。未发生激活，原版本继续可用。

用 `JsonStateStore` 保存公开记录，在独立 Python 进程中读回，补入新版验证材料并重新核查。通过后显式激活，回到原进程再次从本地材料复算，通过新样本得到净变化 7。原始失败记录仍可查。只改样本编号、删除旧反例、改无关字段或仅替换未失败分区都不能唤醒。

另一组测试从 v1 的净变化派生 v2 的比值，恢复后对新材料得到 0.25。撤回 v1 后 v2 也只允许历史回看。目录版本、必保目标或本地复算结果不一致时拒绝恢复。六组协作对照也改用登记表并保护流入、流出两项原始观察，协议和结算结果保持不变。这些结果用于机制回归，未验证真实材料收益。

### 同源转述对照

用 4 条合成直接观察，提前固定每种策略的总读取预算为 16。每次读取成本为 1，计入原始投影和本地复核，弃答也计入分母。原始输入直接作为预期答案，仅用于检查重复计权和成本记录。

| 策略 | 正确数 | 每题去重后来源 | 原投影读取 | 复核读取 | 总读取成本 |
| --- | --- | --- | --- | --- | --- |
| 单角色 | 4/4 | 1 | 4 | 4 | 8 |
| 两角色重复读取相同来源 | 4/4 | 1 | 8 | 8 | 16 |

增加角色没有增加可核验来源。这组构造测试没有使用模型，也无法推断不同视角在现实任务中的收益。

### 互补证据对照

**在这组样本里，补齐缺失输入才能解题，增加角色或来源数量本身没有提高正确率。** 两个角色各拿一项输入，和一个角色拿到同样的两项输入，结果及计费相同。两个不同来源只重复一项输入，仍无法求出净变化。

在仓库根目录运行 `python -m lantern.studies.coordination_study`。本轮协议摘要为 `7e4311c31e767004d4ae0d836c90641d8b82d212f43eb3b62f93fae9cb5067b5`。详见[实验实现](../../lantern/studies/coordination_study.py)、[连续与暂停执行对照](../../lantern/tests/studies/test_coordination_study.py)和[调用示例](../guides/PLUGIN.md)。

用两条训练、两条验证材料试用并激活整数减法，用一条校准材料确定每题最多读取 4 次、核查 1 次。测试为流入量与流出量各取 0、1、2 的九种组合。先固定角色可读的轴、材料编号、预算及样本，再提交六组预测并统一结算。每次读轴和每次规则核查各计 1，未答计入正确率分母。表中后三列的成本覆盖全部九题。

| 策略 | 不同输入轴数 | 每题原件数 | 答对 | 未答 | 首次读取 + 复核 | 规则核查 | 总成本 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 单角色只读流入 | 1 | 1 | 0/9 | 9 | 9 + 9 | 0 | 18 |
| 两角色同源重复流入 | 1 | 1 | 0/9 | 9 | 18 + 18 | 0 | 36 |
| 两角色异源重复流入 | 1 | 2 | 0/9 | 9 | 18 + 18 | 0 | 36 |
| 两角色分读同一原件的流入和流出 | 2 | 1 | 9/9 | 0 | 18 + 18 | 9 | 45 |
| 两角色分读不同原件的流入和流出 | 2 | 2 | 9/9 | 0 | 18 + 18 | 9 | 45 |
| 单角色同时读这两份原件 | 2 | 2 | 9/9 | 0 | 18 + 18 | 9 | 45 |

- 45 次在首次复核后暂停并恢复，整组结算与连续运行一致。各组冲突均为 0。输入冲突、规则冲突与撤回由单独的反例测试覆盖。
- 两个原件可以共同支持一条路径。九题都只有一种减法推导，所以独立交叉确认次数均为 0。来源编号由实验提供，不能证明真实资料独立。
- 原件归属现在参与普通核实、追问、精简和蒸馏。用两份低成本转抄件与一份较贵的独立原件做回归，精简和蒸馏都保留了独立原件。撤回必需的见证后，确认目标及其下游失效，无关答案仍可保留。
- 这是合成机制对照。没有调用模型，计费不包含模型请求、token 或跨进程调度。现有证据支持保留单角色默认路径。真实材料和宿主模型上的收益仍未验证。

### 从问题生成第一批轴

[首轮选轴对照](../research/axes/AXIS_PROMPT_STUDY.md)发现，单个冲突读数只保存一方引文，分开提问则能保留两方。两项读取完成时，即使内容不一致，依然可返回 `resolved`。另用企鹅原始数据复现了错行和缺失标记误读。已调整主会话及逐轴摘录提示，程序仍只检查文本包含关系。本轮真实四题对照在首题因连接被拒停止，未计为跳过成功。

[首轮选轴判据](../research/axes/AXIS_SELECTION.md)在 2,048 组三位二值函数与选轴组合上逐项通过独立穷举核对。两组 `resolved` 回包的值和引文完全一致，复核能区分重复问同一份记录和读取器答错原件。另有 48 组双列方案在白葡萄酒原表前 32 条上充分，在全表中全部出现反例。最小保留数仅对登记的区别有效。离线标注和原文比对均未接入生产评分。

[从相反解释推出下一问](../research/axes/AXIS_GROWTH.md)完成 32 组联合读数对照、308 组误差边界对照和 20 组天平迁移检查。当前 Codex 会话通过 Python `HostModel` 逐条摘录了两条天平记录。工单试验的候选关系与预计读数只在测试端用于复算。本轮 DSH headless 首题仍收到 `ECONNREFUSED`，宿主能否独立提出有区分力的补测问题尚未确认。

[提示词](../../dsh/lib/guidance.mjs)在宿主组装 `tool:lantern` 时引导当前 Agent 先形成可核查的观察问题，再按需复用已有轴。主会话直接填入原工具参数，未新增操作、模型请求类型、长期轴写入或框架自指。

[宿主测试](../../dsh/tests/lantern-plugin.test.mjs)使用本机 DSH 的 Cordis、系统提示服务、工具服务及原生执行器。全工具时只注入一次，仅投影可见时不提示未开放的辅助工具，隐藏投影时不注入本段。另通过安装目录加载了链接到工作区的插件，确认相同结果。预设的中文请求通过 Python host 分别核对交付日期和退回原因，复检结论保持缺失。这部分使用替身读数，不证明宿主模型能自主选轴。

上一版提示词进行了一次 `headless` 只读新会话尝试，只给出两份交付记录和目标，未指定轴。当前模型网关返回 `TRANSPORT / ECONNREFUSED 127.0.0.1:3425`，未进入工具调用。未更换模型、重配网关或重启桌面宿主。

### 此前的真实宿主检查

DSH `0.2.2-rc.5` 通过 `headless` 新会话、只读权限和仓库 `dsh/profile.patch.yml` 进行了三次尝试。第一次要求中文 `project → evidence`，第二次是普通算术对照，第三次重试中文材料投影和证据回查。三次均在第一步返回 `TRANSPORT / ECONNREFUSED 127.0.0.1:3425`，宿主记录的输入输出 token 均为零。真实模型路由和工具介入效果仍待验收。没有切换模型、修改网关配置或重启用户的 web 宿主。

---

## 修复前的复审记录

以下结论及行号对应 `e47c423`，用来说明本轮变更的原因。当前状态以上方执行结果为准。

**建议保留 M7 多 Agent 协同目标，先解决“另一名 Agent 凭什么相信这条结论”。** 只改结论值再单独导入，系统仍显示已核实。两次合法投影却可能因编号相同而无法共同入库。直接汇聚这些记录，既可能采信错误答案，也可能拒绝有效证据。

### 基线结论

| 阶段 | 已有证据 | 尚未达到的计划要求 |
| --- | --- | --- |
| M0 基线 | `d51fbb3` 可定位，当前版本测试通过 | 本轮复审固定在 `e47c423`，不包含未跟踪的研究目录 |
| M1 分区 | 同源默认降为内部检查，缺身份可以报告未知 | 缺验证数据仍能通过，双表时可能比错来源，换版未使下游指纹失效 |
| M2 候选 | 纯数据契约，宿主可做静态审查和查重 | 输入数量、适用范围、原理与模板的对应关系检查不完整 |
| M3 触发 | 已有限定模板、分级和休眠接口 | 触发字段未约束选材，登记顺序影响结果，最终测试分数能改变候选状态 |
| M4 激活 | 可信工厂可创建新版本，旧快照在进程内仍可读 | 缺可复核的验证记录、撤回隔离和重新启动后的版本恢复 |
| M5 实验 | 已有四分区声明和一次性结算接口 | 样本可比性、策略冻结、重复评分、无胜者处理均需补齐 |
| M6 宿主 | [12 月 21 日真机记录](M6_ACCEPTANCE.md)和本轮本地检查 | 后续两次插件改动尚缺同版本新会话验收，中文输入仍有条件性故障 |
| M7 协同 | 有投影事件、证据索引、重复导入去重和同 ID 冲突拒绝 | 缺跨调用的稳定身份与逐结论核验，暂不能直接采信导入状态 |

### 基线证据与范围

- Python 3.12.14 的 `python -m unittest discover -s lantern/tests -t . -p "test_*.py" -q` 通过 611 项。`python -m compileall -q lantern` 和 `git diff --check` 通过。
- `node --test dsh/tests/lantern-plugin.test.mjs` 通过 5 项。覆盖工具注册和子进程交互，模型使用测试替身。单独启动 `python -m lantern.plugin_host`，`describe` 返回 9 个操作，`review_operation` 对已登记比例运算返回 `duplicate` 和 `["ratio"]`。
- DSH `0.2.2-rc.5` 已安装插件指向工作区，`lantern-plugin.mjs` 和 `cordis.patch.yml` 与源码逐字节相同。临时 `DSH_HOME` 下执行 `--profile web --patch dsh/profile.patch.yml --dump-config`，配置中出现 `lantern-projection` 和模块路径。该检查只覆盖直接 patch 解析。
- [原验收](M6_ACCEPTANCE.md)记录了新会话的 8 个工具和两次工具调用。便携装配与介入提示在此后又有 `d3f6abd`、`e47c423` 两次提交。本轮没有重启用户宿主、开启真实模型会话或测量提示效果。
- 以下反例来自本地临时探针和代码检查，尚未写入测试套件。文件位置按 `e47c423` 标注。P0 会误报验证、污染协作输入或中断宿主请求，P1 影响后续接入和收益判断。

## P0 · 汇聚前必须解决的问题

### 1. 导入的结论与支撑材料可以脱节

先把下列一行发给 `python -m lantern.plugin_host`，再把返回的 `response.bundle` 作为 [evidence 操作](../../lantern/plugin_host.py#L130)的 `request.bundles` 数组元素提交。

```json
{"operation":"project","request":{"subject":"test","goals":["x"],"axes":[{"key":"x","question":"x?"}],"facts":{"x":1}}}
```

| 只改变一项 | 观察到的结果 |
| --- | --- |
| 原包重复提交 | 去重成功，保留一条结论 |
| 仅将 `agent.claims[0].value` 改为 42 | 证据值和事件答案仍为 1，索引返回 `42 / verified` |
| 另做一次投影，改为 `revision="2"`、`x=2`，与原包一起提交 | 两次均生成 `projection-lantern-projection-1/claim-x`，合并报 `conflicting evidence id` |
| 增加彼此独立的直接目标 `y` 和事实 `y=2` | 两条结论各引用全部两条证据，无法据此判断撤去 y 是否影响 x |

[状态回读](../../lantern/framework/agents/agent_contracts.py#L671)检查任务归属和引用是否存在。[运行时](../../lantern/framework/agents/runtime.py#L179)为整次投影共用证据与通过的规则集合。[插件](../../lantern/framework/plugin.py#L375)每次创建运行时，[投影编号](../../lantern/framework/agents/runtime.py#L314)从任务内计数重新开始。[索引](../../lantern/framework/agents/evidence_index.py#L29)拒绝同 ID 异内容的保护应该保留。

当前 `evidence` 是查询接口，以上操作没有改写正式答案。风险在于下一阶段若按导入的 `verified` 直接汇聚，就会把来源方的声明当成本地核验。即使包内字段彼此一致，来自外部的整包也仍需可信来源或本地复算。

### 2. 独立验证可以在缺少验证计数时通过

把下列请求交给 `python -m lantern.plugin_host`。其中只提供拟合计数和两个分区标签。

```json
{"operation":"conditions","request":{"fit_counts":[10,10],"fit_errors":[1,2],"objective":"validated","fit_partition":{"source":"dataset-A","version":"v1","fingerprint":"split-fit"},"validation_partition":{"source":"dataset-B","version":"v1","fingerprint":"split-validation"},"calibrate_key":"c"}}
```

实际返回 `validated`、`independent`，候选值为 `2.0`。[宿主](../../lantern/plugin_host.py#L384)把未提供的验证计数和错误数逐项补为拟合数据。[分区判断](../../lantern/framework/contracts.py#L690)只比较声明的来源名。改为同源时默认正确返回 `validation_internal`，但直接向 Python host 传字符串 `"false"` 又能放行内部检查。

另用 [分区测试夹具](../../lantern/tests/evaluation/test_partition_identity.py#L10)构造两张表，前表 fit/validation 为 A/B，后表为 B/A。[约简函数](../../lantern/framework/evaluation/conditions.py#L637)使用前表的 A 拟合、后表的 A 验证，却比较后表的 B/A，报告独立。保持数值不变，只换验证版本与划分指纹，约简和校准候选的指纹均未变化。

这里能确认的是数据复用和身份绑定错误。两份独立材料也可能出现相同的计数，不能用数值相等判定重叠。缺少样本归属证据时要说明独立性依据的局限。

### 3. Windows 管道的中文输入仍可能中断请求

在 `PYTHONUTF8=0`、`PYTHONIOENCODING=cp936` 下，向 `python -m lantern.plugin_host` 连续写两行原始 UTF-8 JSON，第一行用 `{"operation":"describe","id":"中文主题"}`，第二行用正常 `describe`。进程因 `UnicodeDecodeError` 退出，零条回复。把 id 换成“完成”时可出现回显乱码。另一个独立反例为先发 `{"operation":[]}` 再发正常请求，字典查找触发 `TypeError` 并结束进程。

[现有测试](../../lantern/tests/integration/test_plugin_host.py#L273)以 ASCII 转义输入检验 UTF-8 输出。[JS](../../dsh/lib/bridge.mjs#L62)写入原始 JSON，[Python 默认入口](../../lantern/plugin_host.py#L531)先由文本流解码，绕开字节分支的处理。[操作分发](../../lantern/plugin_host.py#L486)也在校验操作类型前查表。该复现限定于指定编码环境，未证明所有 DSH 会话都会乱码。

## P1 · 动态骨架与实验可信度

### 4. 从缺口到激活仍缺连续的证据

- **静态审查**。将 [候选夹具](../../lantern/tests/operations/test_operation_activation.py#L15)的 `ratio` 缩为一个输入，宿主仍返回 `accepted`。[构造检查](../../lantern/framework/operations/operation_candidates.py#L62)只在恰有两个输入时比较单位，[查重](../../lantern/framework/operations/operation_candidates.py#L117)未比较作用域和原理。
- **触发与选材**。[触发映射](../../lantern/framework/operations/operation_triggers.py#L74)将 `needs_evidence` 也归为投影碰撞。[生成器](../../lantern/framework/operations/operation_triggers.py#L118)未用 `trigger.slots` 限定字段。用 [三字段夹具](../../lantern/tests/operations/test_operation_triggers.py)指定字段 c，首个候选却取 a、b。倒序登记后首个候选和指纹改变。输出单位位置填入了对象范围。仅凭字段同单位和原理列表无法说明某条原理支持这一运算。
- **分级与激活**。固定拟合和验证收益均为 1、方向一致，仅将 `test_gain` 从 0 改为 −1，[分级](../../lantern/framework/operations/operation_triggers.py#L193)就从 `validated` 变为 `dormant`。若该参数指最终留出集，便与 M5 隔离要求冲突。将候选 JSON 的状态改为 `validated`，省略分级，配合可信工厂仍可[激活](../../lantern/framework/operations/operation_activation.py#L89)。工厂保持原理 key、改掉来源也能通过。该路径需要 Python 端工厂，DSH 的静态审查没有执行代码的能力。
- **撤回与回放**。撤回 v1，再以 `owner="v1"` 激活不同规则生成 v2，v2 继承了已撤回规则。再次[撤回 v1](../../lantern/framework/operations/operation_activation.py#L132)返回 v2 的 active 记录。`describe()` 导出事件元数据，进程内 `resolve` 能访问旧快照。截至本次复审，生产代码中未找到将生成、分级、激活及跨进程恢复串入正式投影的调用链。

### 5. 实验矩阵可能选错策略

[结算函数](../../lantern/framework/evaluation/experiment_matrix.py#L133)先按名称构造字典，再按答对数量、总成本选优。用 [实验夹具](../../lantern/tests/evaluation/test_experiment_matrix.py)登记等成本的 a、b 后调用 `finalize`。

| 输入 | 当前结果 | 应有行为 |
| --- | --- | --- |
| a 为 9/10，b 为 80/100 | b 胜 | 先判样本是否可比，禁止直接比答对总数 |
| a 为 10/10，b 为 8/10，再报 a 为 0/10 | 后一条覆盖前一条，b 胜 | 拒绝重复评分 |
| 两者均 0/0 | 首个策略胜 | 无有效结果 |
| 两者均 3/4 且成本相同 | 首个策略胜 | 并列，交换登记顺序不改变结论 |

`test_isolated` 和 `model_cannot_write_answer` 是固定返回值。现有接口允许调用方提交汇总分数，单凭输出无法验证样本集合、冻结的预测、实际模型权限和标签使用过程。这说明报告证据不足，不能由此断言现实实验发生过数据泄漏。

### 6. 其他会影响复算或接入的边界

| 位置 | 复核结果 |
| --- | --- |
| [条件执行](../../lantern/framework/evaluation/conditions.py#L196) | 同一棵树的首项传整数 0 得标签 `0`，传文本 `"0"` 得 `1/10`。显式答案只允许整数位，事实和读取结果则用了 Python 真值 |
| [轴质量](../../lantern/framework/plugin.py#L361) | 同 key 异问题的规范能改掉实际发给模型的问题。隔离 y 后若仍传 y 的事实，连有效的 x 也失败。无质量库时 `include_unrated=False` 仍能投影 |
| [蒸馏恢复](../../lantern/plugin_host.py#L160) | x 从 1 改为 2，重放答案不同而 `memory.to_dict()` 相等。当前恢复比较这份摘要，未绑定答案。启用存储时种子含原始 facts，公开报告与私有状态需区分 |
| [宿主契约](../../dsh/lib/tools.mjs#L83) | JS 要求 `bundles`，Python host 收到 `evidence` 空请求时却成功返回空索引。当前插件[依赖](../../dsh/lantern-plugin.mjs#L14) `systemPrompt`，安装验收需覆盖该依赖和工具可见性 |
| [用例与文档](../../lantern/framework/evaluation/budget.py#L280) | [README](../../lantern/README.md) 和 [FRAMEWORK](../guides/FRAMEWORK.md) 仍使用旧单预算调用。实际需要条件预算、读取预算和映射。[JS 测试](../../dsh/tests/lantern-plugin.test.mjs#L10)固定本机 Python 路径 |

执行优先级、各项依赖和验收方式统一维护在 [ROADMAP.md](ROADMAP.md)。以下保留此前审查依据，历史测试数量和待办状态以当时版本为限。

---

## 历史记录 · 2026-12-20 初审及后续补记

审查日期为 2026-12-20。本轮以当前工作区代码、接口文档、测试和离线实验为依据，重点检查架构边界、数据流、失败回退、成本单位和可验证性。没有根据某一个新案例临时增加维度。

### 历史审查证据

- `python -m unittest discover -s lantern/tests -t . -p "test_*.py" -q` 通过 545 个测试。
- `python -m compileall -q lantern` 通过。
- `git diff --check` 通过。
- 条件预算与复查接入有专门的构造测试，覆盖候选排序、映射错误回退和搜索上限回退。
- 通用 Agent 阶段 A 已增加只读运行时契约测试，覆盖状态流、权限、预算、工具版本、失败封装和确定性回放。
- DSH 接入已增加自动按需插入、依赖挂起、级联卸载、休眠唤醒、轴贡献、领域快照、能力代次、热替换恢复和清理失败测试。
- `AgentRuntime.project()` 已增加动态能力唤醒、轴快照投影和运行中能力变化暂停测试。
- 动态规则目录已增加模块规则登记、领域编译、卸载撤销和旧领域快照回放测试。
- Agent 状态已增加 JSON 导出、严格回读、任务归属校验和中断提案恢复测试。
- Agent 运行时已按契约、工具、动态模块和状态机拆分，并保留旧门面导入兼容测试。
- 工具 schema 已增加定义校验、输入阻断和输出失败测试。
- 动态模块状态已增加 JSON 导出、同版本重新激活和版本不匹配拒绝测试。
- `JsonStateStore` 已增加原子保存、公开 JSON 限制和摘要篡改检测测试。
- Agent bundle 已增加 Agent 状态与动态模块状态联合恢复测试。
- Agnes 真实模型自检已通过 `AgentRuntime.project()` 执行观察、规则提议和本地结果验证，未把模型输出直接写入正式状态。
- 动态模块恢复已增加事件序号连续、代次单调、前后状态和合法热替换历史校验。
- `AgentRuntime.project()` 已增加公开投影回放记录和结果指纹，原文引文与模型响应不进入 Agent 状态导出。
- `EvidenceRecord` 和 `DerivedClaim` 已接入 `AgentState`，每次投影事件公开证据引用和派生结论引用，恢复时校验引用完整性。
- `EvidenceIndex` 已提供跨任务证据和派生结论的确定性合并、来源范围筛选、身份冲突拒绝和 JSON 回读。
- `AxisSpec` 已把轴的领域、观察角度、适用条件、证据政策、版本和指纹接入 `DynamicAxisCatalog`，旧 `Axis` 注册自动生成默认规范。
- `RuleSpec` 已把动态规则的来源、版本、适用范围、证据政策和稳定指纹接入 `DynamicRuleCatalog`。
- `AxisFeedback`、`AxisQuality`、`AxisQualityPolicy` 和 `AxisQualityStore` 已提供带轴指纹的反馈记录、带先验的分层权重、生命周期建议和资格门控。动态领域编译已接入显式质量过滤，默认先验强度为 4，`wrong=1`、`insufficient=0.25`、`question_error=0.5`，`path_error` 不影响轴质量分。
- `JsonStateStore` 已接入 `AgentRuntime.save_bundle()` 和 `restore_stored_bundle()`，形成统一运行时恢复边界。
- 动态模块已增加显式审批、撤销审批和自动插拔阻断测试。
- `DynamicModuleSpec` 已固定 `source`、`cost` 和 `risk` 字段，`approval_policy` 可依据三者阻止未审批模块激活。
- 动态模块导出已记录审批状态、理由、来源、成本和风险，恢复时会拒绝篡改后的审批记录。
- 审批导出只保存凭据的 SHA-256 摘要和主体标识，不把原凭据写入 bundle。
- `approval_authorizer` 已增加拒绝、放行和恢复后重新授权测试，恢复不会把旧批准直接当作新授权。
- `python -m lantern` 已提供只读 CLI 的初始化、状态查看、模块列表、审批、单次工具执行、本地确定性投影和 Agnes 结构化模型投影，投影命令统一经过 `ProjectionPlugin`。
- `ProjectionPlugin` 已提供宿主无关的清单、请求、响应和运行 bundle 契约，可复用 DSH 动态模块的自动装载和快照机制。
- `python -m lantern architecture` 已输出与 `docs/design/ARCHITECTURE.md` 对齐的功能层清单和依赖边界。
- `python -m lantern.plugin_host` 已提供跨进程 JSON Lines 九个 host operation，包含模型桥接、证据索引、蒸馏、轴质量、关系计算、条件规划和运算审查。
- 真实 Agnes 端到端验证已通过，覆盖文档观察、DSH 自动装载、模型规则提议、本地规则验证和 verified claim。
- 宿主模型绑定已加入 `ProjectionPlugin(model_provider=...)`，支持复用宿主当前实时模型调用。
- 动态模块已增加异步 disposer 适配和依赖卸载顺序测试。
- `ConditionCandidate`、`ReviewBatch`、`ReviewOffer` 和 `ConditionReviewLink` 已增加候选、来源、批次和路径指纹测试，回退原因与原始复查目标也有回归覆盖。
- 本轮新增投影证据契约、跨任务索引、轴规范、规则来源、轴质量反馈和质量门控测试。提交后仍需验证工作区干净，并保留旧状态恢复兼容。

测试通过说明当前已覆盖的行为保持一致。它不能说明候选收益已经具有现实校准能力，也不能说明跨版本的候选映射一定安全。

### 历史审查中的系统不变量

#### 1. 规划和读取分离

`ReviewBatch.prepare`、`ReviewBatch.plan`、`ReviewBatch.plan_conditions`以及条件精简函数都在读取事实以前运行。复查预约在执行时重新检查会话、问题、价格和分支，旧预约失效后不会自动挪用新事实。

#### 2. 答案、证据和经验排序分开

复查参考票、交互拟合、条件精简和模型输出都不能直接写入正式答案。候选规则仍需经过登记的领域规则核查。冲突和越界会撤回当前选择。

#### 3. 搜索未完成时不声称最优

条件树、条件预算和复查预算都能报告搜索上限。条件预算的严格模式不会返回半截分配，复查接入的默认模式会回到原复查计划。

#### 4. 私有证据不会进入普通导出

材料原文、读取器、复查票据和精确关系值被标记为私有，普通 `to_dict()` 只导出结构和可复算的公开统计。

#### 5. 条件树已经具备动态骨架

固定条件集和自适应查询树都来自同一组二分格表。`next_condition` 和 `label_for` 能沿分支唤醒或停止条件，说明“骨架因问题生长、因结果精简”的机制已经有了可执行载体。

### 历史缺口和阶段补记

#### 已完成 条件候选身份和出处

`ConditionCandidate` 现在保存来源范围和条件关系表指纹，并提供覆盖候选内容的确定指纹。`ReviewBatch` 提供批次指纹，`ReviewOffer` 提供复查路径指纹，`ReviewBatch.link()` 会把这些身份绑定到 `ConditionReviewLink`。直接构造链接仍保留旧接口兼容性，未绑定新批次身份时不具备同等级的过期保护。

旧批次映射的风险已由安全链接路径拦截。使用 `ReviewBatch.link()` 时，批次、来源、路径和候选任一指纹变化都会停止条件排序。直接构造的兼容链接仍需要调用方自行承担身份绑定责任，后续应逐步迁移现有调用点。

**验收要求**

- 候选必须携带可比较的来源指纹和适用范围。
- 批次重建、领域版本改变、问题或复查范围改变时，旧链接必须进入 `stale` 或 `unavailable`。
- 无法证明对应关系时不能静默采用候选排序。

#### 已完成 回退结果可观察

`ReviewBatch.plan_conditions` 现在在回退结果上公开 `strategy`、`fallback` 和 `fallback_reason`，并可接收同一批次的原始 `fallback_plan`。候选级原因仍保存在 `reasons` 中，批次级失败原因保存在 `fallback_reason`。

现在“条件排序有效”与“条件排序回退”分别由 `strategy`、`fallback` 和 `fallback_reason` 表示。严格模式仍用于取得未回退的诊断结果，生产调用可以直接记录默认回退原因。

**验收要求**

- 计划结果公开 `strategy`、`fallback` 和 `fallback_reason`。
- 回退必须保留候选级别的原因和批次级别的原因。
- 回退时应保留调用者原本指定的复查目标，例如 `detected` 或 `errors`，不能悄悄改成默认目标。

#### 已完成 P1 两种成本尚未形成资源模型

`ReviewBatch.plan_conditions(condition_budget, read_budget, links)` 现在使用两个独立预算：候选按其 `cost` 在 `condition_budget` 内分配（激活哪些候选），offer 按报价在 `read_budget` 内分配（读取哪些复查）。两预算不抵扣，任一预算的余量不能支付另一项。`ReviewPlan` 公开 `read_budget`、`condition_budget`、`estimated_cost`、`estimated_condition_cost`、`condition_selected`；`ReviewRun` 公开 `spent` 与 `condition_spent`。旧单预算签名已删除。条件搜索未完成时不激活候选，不静默退回部分选择。

**验收要求**

- 明确区分 `condition_budget`、`read_budget` 和可选的复查代价。
- 规划结果同时报告两种预计成本和实际消耗。
- 默认模式继续保持旧 `ReviewBatch.plan` 的单一读取预算行为。

#### 已完成 P1 候选收益仍由调用方任意提供

`calibrate_candidate(key, reduction, *, cost, source_scope)` 从冻结的 `ConditionReduction` 生成候选收益：按验证格的支持量加权，取拟合/验证方向一致比例乘以 retained 条件保留的区分度；候选记录 `value_formula`、`value_partitions`、`value_support`、`value_uncertainty` 和冻结 reduction 指纹。方向冲突、支持不足、搜索未完成或值不大于零时候选进入 `unavailable` 且 `value=0`，规划不会选取。生成器签名不含任何标签入口，留出标签在结构上无法进入。显式 `condition_candidate` 接口保留，但生成的候选带可回放溯源。plugin_host 的 `conditions` operation 可用 `calibrate_key` 在 reduction 之后直接生成候选。

**验收要求**

- 增加候选收益生成器，输入只能是冻结的拟合、验证和成本记录。
- 候选保存收益的计算公式、材料分区、支持量和不确定性。
- 验证方向冲突、支持不足或收益区间跨过零时，候选自动降为不可用。
- 先保留调用方显式收益接口，直到新生成器通过对照测试。

#### 已完成 P2 条件树缺少运行时绑定层

`ConditionSession` 通过 `InquirySession.condition_tree(reduction, bindings)` 把题号绑定到领域轴。执行时已记录的观察或事实以零成本复用，新条件经会话 reader 写入同一观察链并计读取成本。`ConditionExecution` 报告 `status`（settled/unbound/needs_evidence/条件观察状态/stale/unresolved）、`label`、`next_condition`、`reason`、`read`、`reused`、`spent`、`scope`。绑定绑定到 app 版本、主体和修订号，scope 变化后旧绑定进入 `stale` 且说明 `scope_changed`。执行不创建正式问题、不改任务或答案；只有复查核查能触发撤回。

**验收要求**

- 增加条件题到领域维度的显式绑定。
- 未知、冲突、越界和未读取分别产生独立状态。
- 已有观察可零成本唤醒，新的观察必须经过同一读取和证据审计链。
- `unresolved` 叶节点必须带有可追问原因，而不是只返回空标签。

#### P2 验证独立性在 `RiskTable` 层没有成为强约束

`reduce_conditions` 在没有单独验证表时会使用 `RiskTable` 自带的验证计数。对于由同一批材料填入的表，`objective="validated"` 仍然可以得到形式上的验证结果。当前文档要求调用方准备独立材料，但对象本身没有记录材料指纹或独立性声明。

**验收要求**

- `RiskTable` 记录拟合、验证和测试分区的来源标识。
- 验证目标默认要求独立分区，使用同一分区时明确标记为内部一致性检查。
- 支持不足与方向冲突继续保持不同状态。

#### 已完成 P2 各投影模块的状态和结果契约还不统一

`SearchResult` 提供统一的搜索结果投影：`status` 保留各模块原状态，`stop_reason` 派生统一停止语义（settled/limit/insufficient/conflict/unavailable/pending），另含 `domain`、`candidates`、`search_limit`、`complete`、`executable`、`spent`。`SearchResult.of()` 支持 `InteractionReport`、`ConditionReduction`、`ConditionPlan` 和 `ReviewPlan`，不修改原对象也不抹平领域字段。`stop_reason(status)` 是共享的粗粒度派生函数。调用方现在可以跨模块比较停止原因，仍可读原对象获取领域解释。

**验收要求**

- 抽出统一的 `SearchResult` 或等价协议，至少包含状态、候选数、搜索上限、是否完整和是否可执行。
- 保留各模块的领域字段，不强行抹平解释差异。
- README 和框架指南只引用统一的停止语义。

#### 已完成 P2 公共数据类的边界校验不完整

`ConditionCandidate`、`ReviewOffer`、`RiskTable` 已增加 `__post_init__` 轻量校验：候选拒绝空标识、非正成本、负或非有限收益、负支持量与非有限不确定性；报价拒绝空状态、负或非整数成本、空问题/分组与错误历史类型；格表拒绝错误格数、非正支持、越界误差、重复题号、长度不符或非有限的概率与验证损失。零成本对缓存报价仍合法，零切割的单格表仍合法。`EvidenceRecord`/`DerivedClaim` 原有的来源、任务绑定与引用完整性校验保持不变，悬空引用在 `AgentState` 边界被拒绝。校验前移到构造入口，错误不再延迟到规划阶段。

**验收要求**

- 为公开构造入口增加轻量 `__post_init__` 或工厂函数校验。
- 保持私有执行票据和原始材料不可构造或不可导出，公开证据描述必须绑定来源和任务范围。
- 为错误类型、零成本、非有限收益、空问题和不一致分区补充测试。

#### P3 可复现基线和实验矩阵还没有冻结

工作区包含大量新模块、数据文件和文档，但尚未形成干净基线提交。当前测试偏重构造数据和离线回放，真实模型调用与候选收益校准还没有成为固定矩阵。

**验收要求**

- 先形成一个可回滚基线，记录测试命令和数据清单。
- 固定训练、校准、验证、测试四个分区，禁止按单个结果改维度。
- 每个数据集同时记录原策略、条件策略、读取成本、误报、漏报、搜索完成度和模型请求数。
- 真实模型只负责提取或排序，不能直接写答案、规则或候选收益。
