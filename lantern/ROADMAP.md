# Lantern 最新开发迭代计划

更新时间：2026-12-21

本文件覆盖此前路线版本，是当前唯一的后续开发计划。历史实验记录、理论推演和已完成实现保留在各自文档中，不再把旧阶段表当作当前进度。

## 一、当前基线

### 已完成的理论到工程链

第 23–26 轮已经定义并实现了“发现结构缺口、提出有依据的候选、试用、验证、撤回、休眠和展开”。第 47–51 轮进一步把关系本身放回灯芯，形成递归关系轴、条件精简和条件树导航。

当前代码已经支持：

- 使用已登记的 Axis、Field、Principle、Operator 和 Rule。
- 根据目标和缺口自动提出 `DimensionHypothesis`。
- 要求候选绑定学科依据、适用条件、推导函数和核查函数。
- 用 `reflection` 重新编译并检查候选，拒绝未登记运算。
- 用 `evolution` 试用候选，区分 accepted、no_gain、unused、conflict 和丢失必保项。
- 用 `retention`、`reduction` 和 `distillation` 精简后重新推导。
- 用 `RelationAxis` 保存关系投影的原始计数、条件顺序和回溯链。
- 用 `ConditionSession` 根据已知分支选择下一项已授权条件。
- 用 `DynamicAxisCatalog`、`DynamicRuleCatalog` 和质量门控管理版本化能力。
- 通过 DSH 插件暴露八个工具和九个 host operation（M2 增加 review_operation）。

### 当前工程基线

- 基线提交：`d51fbb3`；当前阶段提交见 git log
- 测试：611 项全绿
- `compileall`：通过
- `git diff --check`：通过
- 现有 P1/P2 阶段：候选身份、双资源预算、候选收益、条件树运行时、统一搜索结果、公共数据类校验均已完成。

### 当前边界

系统能够在已登记的学科依据和运算语法内生成新维度。系统还不能自动创造一个全新的基础运算，并为它自动找到、核验和绑定外部学科依据。模型只能提供候选数据，不能直接写入正式规则、答案或候选收益。

## 二、开发原则

1. 新维度必须从结构缺口、投影矛盾或关系沉睡中产生。
2. 候选必须绑定输入语义、单位、对象范围、学科原理、来源、适用条件、预期、反驳条件和验证材料。
3. 候选先作为不可执行数据存在，经过类型检查、依据检查和独立验证后才能进入规则目录。
4. 训练、校准、验证、测试四个分区必须有独立身份，不能只用数字上的两张表代替材料独立性。
5. 新维度试用必须保留完整骨架作为对照，失败时撤回并留下反例。
6. 真实模型只负责观察、摘录或排序，不能代替领域规则核查。
7. 所有计划都必须报告搜索是否完成、候选是否可执行、读取成本、核查成本和回退原因。
8. 先完成单进程、单任务、可复算闭环，再考虑多 Agent 协作。

## 三、最新迭代顺序

### M0 · 基线冻结（已完成）

目标是把当前代码固定成可回滚基线。

完成情况：基线提交 `d51fbb3`，编译和差异检查通过。后续改动都在该基线上继续，实验数据和计划文档单独记录。

### M1 · 强化验证分区身份（已完成）

目标是让“验证通过”同时具备数值依据和材料身份依据。

实现：`PartitionIdentity(source, version, fingerprint)` 进入 `RiskTable` 的 fit/validation/test 身份字段；`validation_independence()` 和 `partition_independence()` 返回 independent/internal/unknown；`validated` 目标默认要求独立分区，同源只能通过 `allow_internal_validation` 显式接受，未知身份降级；分区身份进入 `ConditionReduction` 状态和指纹；plugin_host 与 DSH schema 支持分区透传。新增 8 项测试，包含同源不同划分指纹仍判 internal 的反例。

范围：

- 为 `RiskTable` 增加 fit、validation、test 的材料来源标识、分区版本和划分指纹。
- 区分独立验证、同源内部一致性检查和未知独立性三种状态。
- `objective="validated"` 默认要求独立验证，调用者明确选择时才允许内部一致性检查。
- 方向冲突、支持不足、分区重叠和独立性未知分别报告。
- 把分区身份纳入关系、条件约简、候选收益和回放指纹。

完成标准：

- 同一材料重复填入 fit/validation 时不会被标成独立验证。
- 分区来源或版本变化会使旧结果进入 stale/unavailable。
- 所有现有条件精简和关系测试保持通过，并增加重叠分区反例。

### M2 · 建立“有依据的运算候选”契约（已完成）

目标是把“新维度”与“新运算”分开。候选运算先是公开、可审计、不可执行的数据。

实现：新增 `OperationCandidate` 与 `OperationCandidateReview`（framework/operation_candidates.py）。候选只含数据字段，不含任何 callable；`__post_init__` 静态检查模板合法性、输入输出角色/单位、ratio/difference 同单位、完整 Principle、来源范围和多来源分区；`from_dict` 支持 JSON 回放；`review_candidate` 在无回调、无执行的前提下给出 accepted/rejected/duplicate，并用 signature 检测已登记等价运算。新增 12 项测试。

新增契约至少包含：

- 输入字段的语义角色、单位和对象范围。
- 输出字段的角色、单位和对象范围。
- 受限表达式或运算模板。
- `Principle` 标识、学科、来源、前提、适用条件、预测和反驳条件。
- 需要的观察和来源范围。
- 拟合、验证、测试分区指纹。
- 候选状态、拒绝原因、验证结果和版本指纹。

边界：

- 不允许模型直接提交 Python 回调或可执行代码。
- 不允许只凭字段名称、单位相同或训练相关性生成正式候选。
- 缺少来源、适用条件或反驳条件时只能保留为 unknown/proposed。
- 与已有运算等价的候选要合并身份，不能重复计作新发现。

完成标准：

- 候选可以 JSON 导出和回放，但普通导出不包含回调和原始材料。
- 类型、单位、作用域、来源和分区检查全部在进入编译器前完成。
- 同一冻结输入重复运行得到相同候选指纹和拒绝原因。

### M3 · 从结构矛盾触发候选运算（已完成）

目标是让候选运算由机制反馈触发，保持“自主提出”与“凭空乱造”的边界。

实现：新增 `OperationTrigger` / `TriggeredCandidate` 与 `framework/operation_triggers.py`。五种缺口类型（projection_collision/shared_premise/read_saturated/high_order_silence/validation_conflict）各自只允许一组模板；`triggers_from_findings` 与 `triggers_from_reduction` 把现有 reflection/contrast/conditions 缺口映射成触发；`generate_candidates` 无触发不生成，只从登记的 Principle 与批准模板产出，并先过静态审查；`grade_candidate` 按 fit/validation/test/direction 分级，失败留 dormant 反例；`benefit_eligible` 要求 validated 且真实参与推导才计收益。新增 9 项测试。

触发来源：

- 已投影记录相同，但结果不同。
- 多条路径共享前提，缺少绕开前提的核查。
- 原始字段全部读过，但现有关系仍无法区分判断。
- 低阶关系沉默而高阶关系可能产生差异。
- 验证分区与拟合分区方向冲突。

候选生成流程：

1. 保存触发缺口的对象、路径、关系和原始证据指纹。
2. 在已批准的表达式模板和领域原理目录内生成候选。
3. 为每个候选生成不同解释下的预测和可证伪条件。
4. 先做静态语义检查，再做拟合、验证和测试。
5. 通过后进入 dormant 候选目录，不直接替换正式答案。
6. 由 `reflection` 和 `evolution` 试用，记录收益、代价、冲突和撤回原因。

完成标准：

- 没有结构缺口时不会凭空提出候选运算。
- 候选记录能回到触发它的原始观察和登记原理。
- 验证收益不足、方向翻转或测试退化时候选保持 dormant/rejected。
- 通过候选只有在真实参与推导时才计入收益。

### M4 · 候选运算接入动态骨架（已完成）

目标是把通过验证的候选安全地接入现有动态轴、动态规则和版本化回放。

实现：新增 `ActivationRecord` 与 `OperationActivationManager`（framework/operation_activation.py）。只有 validated 候选可激活；可执行回调只由调用方提供的可信 `rule_factory` 注入，候选本身仍不可执行，且工厂必须保留候选的 Principle。激活产生新的不可变 Lantern 版本，base 版本不含新规则；撤回产生新代次、标记 withdrawn，但旧版本仍可 resolve 回放、候选与来源保留。事件导出无回调。新增 7 项测试。

范围：

- 让候选运算进入 `DynamicRuleCatalog` 前经过显式状态转换。
- 区分 proposed、validated、dormant、active、superseded 和 rejected。
- 规则激活产生新领域版本，不修改旧领域快照。
- 旧任务继续使用旧版本，新任务按质量门控选择可用规则。
- 失败或来源失效时撤销激活并保留历史结果。
- 关系轴、条件树和条件预算只读取 active/validated 规则。

完成标准：

- 未验证候选不能被 `Lantern.run()` 或条件执行层使用。
- 新版本激活后旧版本可以完整回放。
- 撤回不会删除候选、来源或失败反例。
- 规则来源、审批状态、版本和指纹都能在事件和 bundle 中恢复。

### M5 · 固定独立实验矩阵（已完成）

目标是把“能运行”与“真实有收益”分开验证。

实现：新增 `ExperimentSplit` / `StrategyResult` / `StrategyScore` / `ExperimentMatrix`（framework/experiment_matrix.py）。四分区身份必须由四个不同 source 的 PartitionIdentity 构成，一旦固定不可变；`record()` 只接受开发期结果，测试标签只能在 `finalize()` 一次性注入，因此不能反改维度。结果分别记录覆盖、读取/核查/条件成本、误报、漏报、搜索完成度和模型请求及角色（模型不可写答案/规则/收益）；对照按正确率优先、成本次之选优，并同时保留通过/失败/无法区分。新增 9 项测试。

固定四类分区：

- training：生成或拟合候选，不用于最终结论。
- calibration：估计候选收益和误报代价。
- validation：决定候选是否可进入下一阶段。
- test：只在最终比较时使用。

每个数据集都记录：

- 原策略、候选策略和回退策略。
- 目标覆盖、核实能力、方向冲突和支持量。
- 读取次数、读取成本、规则核查次数、条件核查成本。
- 误报、漏报、搜索完成度和候选状态。
- 模型请求数量及其仅观察/摘录/排序的角色。

完成标准：

- 分区、候选集合、预算和评价规则在运行前固定。
- 不能根据测试答案逐条增加或删除维度。
- 真实模型输出不直接写入答案、规则或收益。
- 结果报告同时保留通过、失败和无法区分的情况。

### M6 · DSH 宿主真实装配验收（已完成）

目标是确认插件在真实宿主链路中可装载、可调用、可回放。详细证据见 [M6_ACCEPTANCE.md](M6_ACCEPTANCE.md)。

检查链：

`源码 → Python/JS 构建 → patch/junction → 宿主进程 → 新会话工具面 → 真实调用 → 结果回放`

验收结果（2026-12-21，判据均取旧代码产不出的值）：

- 装配链：bundle 是 junction 直连 `D:\探索\dsh`，源码与安装副本的 `lantern-plugin.mjs` / `cordis.patch.yml` SHA-256 一致。
- 宿主进程：detached-restart 换 PID 22840→23432，两次采样间隔 25s 稳定；新 URL token 从 web-3080.log 末行取得。
- Python host：describe 上报 9 个 operation（旧代码 8 个）；M3 触发生成→分级→收益、M4 激活→撤回→回放、M5 四分区矩阵→对照均在真实 host 进程可复现。
- 新会话工具面：8 个 lantern_ 工具齐全，含 M2 新增的 `lantern_review_operation`。
- 真实调用：`review_operation` 返回 `duplicate` + `equivalent_operators=["ratio"]`；`conditions` 返回 `validation_internal` + `validation_independence="internal"`。
- 沿用边界：新会话才能看到最新 schema，旧会话工具面固定；可选宿主能力缺失时核心工具继续可用。

### M7 · 多 Agent 协同（下一阶段）

M1–M6 已稳定验收，进入多 Agent 协同。

最小协作协议固定：

- 共享 task、subject、revision、workspace 和材料版本。
- 每个 Agent 只能提交带来源和规则身份的 proposal 或 claim。
- 关系、验证、精简和汇聚 Agent 不共享不可审计的私有答案。
- 汇聚只接受通过验证的结果，保留冲突和拒绝记录。
- 先做单进程可回放协调，再评估跨进程和分布式调度。

## 四、暂不纳入当前计划的事项

- 让模型自由生成 Python、任意回调或未受限公式。
- 仅凭字段相关性自动声称学科原理成立。
- 自动从外部网页采纳原则而不经过来源核验和领域确认。
- 用单次测试提升替代跨数据集独立验证。
- 在没有多 Agent 共享身份协议前扩展分布式调度。
- 把条件树或关系交互直接接管正式答案和复查排序。

## 五、每个阶段的统一交付格式

每个阶段结束时必须同时更新：

1. 源码和专项测试。
2. `SYSTEM_AUDIT.md` 中的完成状态和剩余边界。
3. 本文件中的阶段状态、提交号和下一依赖。
4. 全套测试、编译检查、差异检查和必要的真实宿主证据。
5. 失败候选、回退结果和无法验证的边界。

没有独立验证或真实宿主证据时，结论只能写成“结构已实现”或“代码级验证通过”，不能写成现实收益已证明。
