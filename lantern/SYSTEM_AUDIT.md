# 系统自审与后续迭代计划

审查日期为 2026-12-20。本轮以当前工作区代码、接口文档、测试和离线实验为依据，重点检查架构边界、数据流、失败回退、成本单位和可验证性。没有根据某一个新案例临时增加维度。

## 一、审查证据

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
- `python -m lantern architecture` 已输出与 `lantern/ARCHITECTURE.md` 对齐的功能层清单和依赖边界。
- `python -m lantern.plugin_host` 已提供跨进程 JSON Lines 九个 host operation，包含模型桥接、证据索引、蒸馏、轴质量、关系计算、条件规划和运算审查。
- 真实 Agnes 端到端验证已通过，覆盖文档观察、DSH 自动装载、模型规则提议、本地规则验证和 verified claim。
- 宿主模型绑定已加入 `ProjectionPlugin(model_provider=...)`，支持复用宿主当前实时模型调用。
- 动态模块已增加异步 disposer 适配和依赖卸载顺序测试。
- `ConditionCandidate`、`ReviewBatch`、`ReviewOffer` 和 `ConditionReviewLink` 已增加候选、来源、批次和路径指纹测试，回退原因与原始复查目标也有回归覆盖。
- 本轮新增投影证据契约、跨任务索引、轴规范、规则来源、轴质量反馈和质量门控测试。提交后仍需验证工作区干净，并保留旧状态恢复兼容。

测试通过说明当前已覆盖的行为保持一致。它不能说明候选收益已经具有现实校准能力，也不能说明跨版本的候选映射一定安全。

## 二、已经成立的系统不变量

### 1. 规划和读取分离

`ReviewBatch.prepare`、`ReviewBatch.plan`、`ReviewBatch.plan_conditions`以及条件精简函数都在读取事实以前运行。复查预约在执行时重新检查会话、问题、价格和分支，旧预约失效后不会自动挪用新事实。

### 2. 答案、证据和经验排序分开

复查参考票、交互拟合、条件精简和模型输出都不能直接写入正式答案。候选规则仍需经过登记的领域规则核查。冲突和越界会撤回当前选择。

### 3. 搜索未完成时不声称最优

条件树、条件预算和复查预算都能报告搜索上限。条件预算的严格模式不会返回半截分配，复查接入的默认模式会回到原复查计划。

### 4. 私有证据不会进入普通导出

材料原文、读取器、复查票据和精确关系值被标记为私有，普通 `to_dict()` 只导出结构和可复算的公开统计。

### 5. 条件树已经具备动态骨架

固定条件集和自适应查询树都来自同一组二分格表。`next_condition` 和 `label_for` 能沿分支唤醒或停止条件，说明“骨架因问题生长、因结果精简”的机制已经有了可执行载体。

## 三、需要优先处理的缺口

### 已完成 条件候选身份和出处

`ConditionCandidate` 现在保存来源范围和条件关系表指纹，并提供覆盖候选内容的确定指纹。`ReviewBatch` 提供批次指纹，`ReviewOffer` 提供复查路径指纹，`ReviewBatch.link()` 会把这些身份绑定到 `ConditionReviewLink`。直接构造链接仍保留旧接口兼容性，未绑定新批次身份时不具备同等级的过期保护。

旧批次映射的风险已由安全链接路径拦截。使用 `ReviewBatch.link()` 时，批次、来源、路径和候选任一指纹变化都会停止条件排序。直接构造的兼容链接仍需要调用方自行承担身份绑定责任，后续应逐步迁移现有调用点。

**验收要求**

- 候选必须携带可比较的来源指纹和适用范围。
- 批次重建、领域版本改变、问题或复查范围改变时，旧链接必须进入 `stale` 或 `unavailable`。
- 无法证明对应关系时不能静默采用候选排序。

### 已完成 回退结果可观察

`ReviewBatch.plan_conditions` 现在在回退结果上公开 `strategy`、`fallback` 和 `fallback_reason`，并可接收同一批次的原始 `fallback_plan`。候选级原因仍保存在 `reasons` 中，批次级失败原因保存在 `fallback_reason`。

现在“条件排序有效”与“条件排序回退”分别由 `strategy`、`fallback` 和 `fallback_reason` 表示。严格模式仍用于取得未回退的诊断结果，生产调用可以直接记录默认回退原因。

**验收要求**

- 计划结果公开 `strategy`、`fallback` 和 `fallback_reason`。
- 回退必须保留候选级别的原因和批次级别的原因。
- 回退时应保留调用者原本指定的复查目标，例如 `detected` 或 `errors`，不能悄悄改成默认目标。

### 已完成 P1 两种成本尚未形成资源模型

`ReviewBatch.plan_conditions(condition_budget, read_budget, links)` 现在使用两个独立预算：候选按其 `cost` 在 `condition_budget` 内分配（激活哪些候选），offer 按报价在 `read_budget` 内分配（读取哪些复查）。两预算不抵扣，任一预算的余量不能支付另一项。`ReviewPlan` 公开 `read_budget`、`condition_budget`、`estimated_cost`、`estimated_condition_cost`、`condition_selected`；`ReviewRun` 公开 `spent` 与 `condition_spent`。旧单预算签名已删除。条件搜索未完成时不激活候选，不静默退回部分选择。

**验收要求**

- 明确区分 `condition_budget`、`read_budget` 和可选的复查代价。
- 规划结果同时报告两种预计成本和实际消耗。
- 默认模式继续保持旧 `ReviewBatch.plan` 的单一读取预算行为。

### 已完成 P1 候选收益仍由调用方任意提供

`calibrate_candidate(key, reduction, *, cost, source_scope)` 从冻结的 `ConditionReduction` 生成候选收益：按验证格的支持量加权，取拟合/验证方向一致比例乘以 retained 条件保留的区分度；候选记录 `value_formula`、`value_partitions`、`value_support`、`value_uncertainty` 和冻结 reduction 指纹。方向冲突、支持不足、搜索未完成或值不大于零时候选进入 `unavailable` 且 `value=0`，规划不会选取。生成器签名不含任何标签入口，留出标签在结构上无法进入。显式 `condition_candidate` 接口保留，但生成的候选带可回放溯源。plugin_host 的 `conditions` operation 可用 `calibrate_key` 在 reduction 之后直接生成候选。

**验收要求**

- 增加候选收益生成器，输入只能是冻结的拟合、验证和成本记录。
- 候选保存收益的计算公式、材料分区、支持量和不确定性。
- 验证方向冲突、支持不足或收益区间跨过零时，候选自动降为不可用。
- 先保留调用方显式收益接口，直到新生成器通过对照测试。

### 已完成 P2 条件树缺少运行时绑定层

`ConditionSession` 通过 `InquirySession.condition_tree(reduction, bindings)` 把题号绑定到领域轴。执行时已记录的观察或事实以零成本复用，新条件经会话 reader 写入同一观察链并计读取成本。`ConditionExecution` 报告 `status`（settled/unbound/needs_evidence/条件观察状态/stale/unresolved）、`label`、`next_condition`、`reason`、`read`、`reused`、`spent`、`scope`。绑定绑定到 app 版本、主体和修订号，scope 变化后旧绑定进入 `stale` 且说明 `scope_changed`。执行不创建正式问题、不改任务或答案；只有复查核查能触发撤回。

**验收要求**

- 增加条件题到领域维度的显式绑定。
- 未知、冲突、越界和未读取分别产生独立状态。
- 已有观察可零成本唤醒，新的观察必须经过同一读取和证据审计链。
- `unresolved` 叶节点必须带有可追问原因，而不是只返回空标签。

### P2 验证独立性在 `RiskTable` 层没有成为强约束

`reduce_conditions` 在没有单独验证表时会使用 `RiskTable` 自带的验证计数。对于由同一批材料填入的表，`objective="validated"` 仍然可以得到形式上的验证结果。当前文档要求调用方准备独立材料，但对象本身没有记录材料指纹或独立性声明。

**验收要求**

- `RiskTable` 记录拟合、验证和测试分区的来源标识。
- 验证目标默认要求独立分区，使用同一分区时明确标记为内部一致性检查。
- 支持不足与方向冲突继续保持不同状态。

### 已完成 P2 各投影模块的状态和结果契约还不统一

`SearchResult` 提供统一的搜索结果投影：`status` 保留各模块原状态，`stop_reason` 派生统一停止语义（settled/limit/insufficient/conflict/unavailable/pending），另含 `domain`、`candidates`、`search_limit`、`complete`、`executable`、`spent`。`SearchResult.of()` 支持 `InteractionReport`、`ConditionReduction`、`ConditionPlan` 和 `ReviewPlan`，不修改原对象也不抹平领域字段。`stop_reason(status)` 是共享的粗粒度派生函数。调用方现在可以跨模块比较停止原因，仍可读原对象获取领域解释。

**验收要求**

- 抽出统一的 `SearchResult` 或等价协议，至少包含状态、候选数、搜索上限、是否完整和是否可执行。
- 保留各模块的领域字段，不强行抹平解释差异。
- README 和框架指南只引用统一的停止语义。

### 已完成 P2 公共数据类的边界校验不完整

`ConditionCandidate`、`ReviewOffer`、`RiskTable` 已增加 `__post_init__` 轻量校验：候选拒绝空标识、非正成本、负或非有限收益、负支持量与非有限不确定性；报价拒绝空状态、负或非整数成本、空问题/分组与错误历史类型；格表拒绝错误格数、非正支持、越界误差、重复题号、长度不符或非有限的概率与验证损失。零成本对缓存报价仍合法，零切割的单格表仍合法。`EvidenceRecord`/`DerivedClaim` 原有的来源、任务绑定与引用完整性校验保持不变，悬空引用在 `AgentState` 边界被拒绝。校验前移到构造入口，错误不再延迟到规划阶段。

**验收要求**

- 为公开构造入口增加轻量 `__post_init__` 或工厂函数校验。
- 保持私有执行票据和原始材料不可构造或不可导出，公开证据描述必须绑定来源和任务范围。
- 为错误类型、零成本、非有限收益、空问题和不一致分区补充测试。

### P3 可复现基线和实验矩阵还没有冻结

工作区包含大量新模块、数据文件和文档，但尚未形成干净基线提交。当前测试偏重构造数据和离线回放，真实模型调用与候选收益校准还没有成为固定矩阵。

**验收要求**

- 先形成一个可回滚基线，记录测试命令和数据清单。
- 固定训练、校准、验证、测试四个分区，禁止按单个结果改维度。
- 每个数据集同时记录原策略、条件策略、读取成本、误报、漏报、搜索完成度和模型请求数。
- 真实模型只负责提取或排序，不能直接写答案、规则或候选收益。

## 四、后续迭代计划

旧阶段 0–7 已被当前实现覆盖，本节只保留最新计划。完整路线和验收标准以 [ROADMAP.md](ROADMAP.md) 为准。

### M0 · 基线冻结（已完成）

基线提交为 `d51fbb3`，当前全套 611 项测试通过，compileall 和 git diff 检查通过。

### M1 · 强化验证分区身份（已完成）

`PartitionIdentity` 已进入 `RiskTable` 的 fit/validation/test 身份字段。`validation_independence()` 返回 independent/internal/unknown，`validated` 目标默认要求独立分区；同源填充降级为 `validation_internal`，未知身份降级为 `validation_independence_unknown`，只有显式 `allow_internal_validation` 才接受同源内部检查。分区身份进入 `ConditionReduction` 状态和指纹，plugin_host 与 DSH schema 已支持透传。新增 8 项测试，含同源不同划分指纹仍判 internal 的反例。

### M2 · 建立有依据的运算候选契约（已完成）

`OperationCandidate` 与 `OperationCandidateReview` 已落地。候选只含数据字段，不含 callable；静态闸门检查批准模板、输入输出角色/单位、ratio/difference 同单位、完整 Principle、来源范围和多来源分区。`from_dict` 支持 JSON 回放，`review_candidate` 给出 accepted/rejected/duplicate 并用 signature 检测等价运算，全程不编译、不执行。新增 12 项测试。

### M3 · 从结构矛盾触发候选运算（已完成）

`OperationTrigger` 限定五种缺口类型与各自允许的模板；`triggers_from_findings` / `triggers_from_reduction` 映射现有 reflection/contrast/conditions 缺口。`generate_candidates` 无触发不生成，只从登记 Principle 与批准模板产出并先过静态审查；`grade_candidate` 按 fit/validation/test/direction 分级，失败留 dormant 反例；`benefit_eligible` 要求 validated 且真实参与推导才计收益。新增 9 项测试。

### M4 · 候选运算接入动态骨架（已完成）

`ActivationRecord` 与 `OperationActivationManager` 已落地。只有 validated 候选可激活；可执行回调只由可信 `rule_factory` 注入且必须保留候选 Principle。激活产生新不可变 Lantern 版本，base 不含新规则；撤回产生新代次、标 withdrawn，但旧版本可 resolve 回放、候选与来源保留，导出无回调。新增 7 项测试。

### M5 · 固定独立实验矩阵（已完成）

`ExperimentSplit` 要求四个不同 source 的 PartitionIdentity，固定后不可变；`record()` 只收开发期结果，`finalize()` 一次性注入测试标签，测试答案不能反改维度。`StrategyResult` 分别记录覆盖、读取/核查/条件成本、误报、漏报、搜索完成度、模型请求与角色，模型不可写答案/规则/收益。对照按正确率优先、成本次之选优，保留通过/失败/无法区分。新增 9 项测试。

### M6 · DSH 宿主真实装配验收（已完成）

证据见 M6_ACCEPTANCE.md。装配链：bundle 是 junction 直连源码、源码与安装副本 hash 一致；宿主经 detached-restart 换 PID 并两次采样稳定。Python host 上报 9 个 operation（旧 8），M3/M4/M5 在 host 进程可完整回放；新会话 8 工具齐全含 review_operation。真实调用：review_operation 返回 duplicate + equivalent_operators=["ratio"]，conditions 返回 validation_internal + internal。判据均取旧代码产不出的值。

### M7 · 多 Agent 协同（下一阶段）

M1–M6 已稳定验收。建立共享 task、revision、材料版本、来源范围和结果身份的单进程协调协议，再评估跨进程调度；Agent 只提交带来源和规则身份的 proposal/claim。

## 五、当前下一步

下一轮做 M7：多 Agent 协同。先做单进程可回放的共享身份协议（共享 task/revision/材料版本/来源范围/结果身份），再评估跨进程调度；Agent 只提交带来源和规则身份的 proposal/claim，汇聚只接受通过验证的结果。
