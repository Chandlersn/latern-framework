# 条件预算规划约定

在把关系树接入任何复查分配实验前写定。这个规划器只决定已登记的条件候选是否进入有限条件预算，不改变原答案、原始问答路径或证据读取次数。

## 候选登记

每个候选由唯一标识、正整数成本、非负收益和一个完整的条件精简结果组成。候选会保存条件关系表指纹和可选的来源范围，便于连接复查时检查身份。收益必须来自冻结的拟合或验证材料，由调用者计算并登记。规划器不读取测试标签，也不从测试结果反推收益。没有给出成本时，采用自适应树平均查看数向上取整，至少记为一个单位。

只有状态为 `ready` 或 `validated` 且条件树完整搜索的候选可以进入分配。方向冲突、支持不足、搜索未完成和其他状态只记录原因，不进入候选集合。零收益候选暂缓。

## 分配规则

给定非负整数预算，候选只能完整选中或完整暂缓。目标是总收益最大。总收益相同时，选择成本较低的方案，再按候选标识的字典序稳定决胜。每个候选最多使用一次，成本总和不能超过预算。

规划器使用确定的 0/1 动态规划。每处理一个候选，累计状态数增加。超过登记的搜索上限时不返回部分方案，所有可选候选标记为 `search_limit`，选择保持为空，计划标记为不完整。

## 边界

条件预算的成本单位只表示已有关系树的查看代价。它不等于原调查的模型请求数，也不自动改变 `ReviewBatch` 的读取预算。正式接入复查分配前，必须另行登记候选问题如何对应关系树的下一项条件，并在冻结的验证材料上比较漏报、误报和实际读取成本。

## ReviewBatch integration

`ReviewBatch.link()` is the safe bridge to a prepared review batch. It stores
the offer index, a candidate fingerprint, the source scope, the batch
fingerprint and the review-path fingerprint. An optional question string must
equal the quoted offer question and acts as a stale-mapping guard. The
candidate key only identifies the condition candidate. It never identifies
the subject, a future reading, or a hidden label. Direct construction of
`ConditionReviewLink` remains a compatibility form without a batch binding.

`ReviewBatch.plan_conditions` uses the candidate value to rank linked offers,
while the offer's quoted cost remains the cost charged to the review budget.
Cached offers keep their ordinary free-selection behavior. Ready offers without
a link are left out of the condition-ranked choices. The method performs no
reader call and does not amend an inquiry answer.

The ordinary `ReviewBatch.plan` path is unchanged. By default, a malformed link
or an allocation search that reaches its limit returns that ordinary plan in
full and exposes `strategy`, `fallback` and `fallback_reason` on the result.
Passing `fallback=False` exposes the strict result instead. A strict
search-limit result selects no paid offer and marks every affected link as
`search_limit`, so a partial allocation is never presented as optimal. An
earlier plan from the same batch can be supplied as `fallback_plan` to retain
its objective and budget when a condition mapping fails.
