# M6 · DSH 宿主真实装配验收报告

验收日期：2026-12-21

## 判据原则

生效判据取旧代码产不出的值，不看退出码、mtime、进程名或探针状态。每层都给出可回查的外部读数。

## 检查链证据

### 1. 源码 → 装配副本

- bundle `lantern-dsh-plugin` 的 source 是 `link:D:\探索\dsh`。
- 安装目录 `C:\Users\lyq\.dsh\profiles\web\node_modules\lantern-dsh-plugin` 是 Junction，Target 为 `D:\探索\dsh`。
- 源码与安装副本的 `lantern-plugin.mjs` 和 `cordis.patch.yml` SHA-256 各自相等。

### 2. 构建 → 宿主进程

- 宿主经 detached-restart 由真实桌面启动器重启，PID 22840 → 23432。
- 两次采样间隔约 25 秒，端口 3080 的 OwningProcess 均为 23432。
- 新 URL token 从 `D:\dsh\logs\web-3080.log` 最后一行 `dsh web:` 取得；旧页面 token 失效属预期。

### 3. Python host 层

`describe` 上报 9 个 operation（旧代码 8 个）：

```text
describe, project, architecture, evidence, distill, axis_quality,
relations, conditions, review_operation
```

M3/M4/M5 在真实 host Python 进程内可完整回放：

- M3：`OperationTrigger` → `generate_candidates` 生成 2 个候选 → `grade_candidate` 得 `validated` → `benefit_eligible(participated=True)` 为真；导出无 derive/verify 回调。
- M4：`OperationActivationManager.activate` 产生 v1，`withdraw` 后 v1 状态 `withdrawn` 且仍可 `resolve` 回放，base v0 不含新规则；事件导出仅含版本/父版本/指纹/状态/代次/原因。
- M5：四分区固定矩阵 `finalize` 后对照最优为 candidate，`test_isolated=true`，模型角色为 rank 且不可写答案/规则/收益。

### 4. 新会话工具面

新会话可见 8 个 `lantern_` 工具：

```text
lantern_project
lantern_architecture
lantern_evidence
lantern_distill
lantern_axis_quality
lantern_relations
lantern_conditions
lantern_review_operation   ← M2 新增，旧代码没有
```

旧会话工具面固定，不把旧会话看不到新工具误判为未生效。

### 5. 真实调用

`lantern_review_operation` 提交有依据候选 + 等价 operator `ratio`：

```json
{"review":{"status":"duplicate","equivalent_operators":["ratio"],"reasons":[]},
 "candidate_fingerprint":"2fd685cd..."}
```

`lantern_conditions` 提交同源分区（A/A）+ `objective=validated`：

```text
reduction.status = "validation_internal"
reduction.validation_independence = "internal"
reduction.validation_source = "A"
reduction.candidates = 0
reduction.fixed_cost = 240
```

两处都是旧代码产不出的结果：M2 去重判定、M1 分区内部性验证。

## 结论

- 装载、注册、调用、回放四段链路均有外部证据，验收通过。
- 判据全部取旧代码产不出的值：9 operation、8 工具含 review_operation、duplicate、validation_internal。
- 未验证的边界：本轮没有真实模型提议与 verified claim 的端到端调用，复用此前融合装载验证的结论；可选宿主能力缺失时的降级沿用既有插件守卫，不在本阶段重复验证。
- 下一阶段：M7 多 Agent 协同，先做单进程可回放的共享身份协议。
