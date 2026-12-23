# Lantern 文档导航

第一次了解 Lantern，可以先读[灯笼投影理论](theory/FOUNDATIONS.md)。前两节从提出者在不同学科间反复求索的经历讲起，写到灯笼的形象如何与后来的多维投影思想相遇。第三节起是可检验的命题、证明与应用。再看[哲学概念如何落到工程](design/PHILOSOPHY_TO_ENGINEERING.md)和[运行时架构](design/ARCHITECTURE.md)。

如果只想运行一次投影，从[项目首页](../README.md#从-cli-观察运行时)开始。要把它接入现有 Agent，先看[插件接口](guides/PLUGIN.md)。沿着[证据缺失后改道](research/axes/EVIDENCE_RECOVERY.md)的研究，可以继续看[原文正确而判断出错时，如何复核和修订关系](theory/CLIS.md)。

## 按任务查找

| 想做的事 | 先读 | 对应代码 |
| --- | --- | --- |
| 把概念关系用于投影、行为验算和修订 | [CLIS 关系语法](theory/CLIS.md) | [关系网和投影](../lantern/framework/knowledge/__init__.py) |
| 理解灯笼、投影与 Agent loop 的关系 | [哲学到工程](design/PHILOSOPHY_TO_ENGINEERING.md) · [工程指南](../lantern/README.md) | [公开接口](../lantern/__init__.py) |
| 定义轴、规则、领域和预算 | [框架手册](guides/FRAMEWORK.md) · [运算生命周期](guides/OPERATION_LIFECYCLE.md) | [引擎](../lantern/framework/engine.py) · [运算目录](../lantern/framework/operations/operation_catalog.py) |
| 把投影接进宿主 | [插件接口](guides/PLUGIN.md) · [Agent 投影桥](design/AGENT_PROJECTION_BRIDGE.md) | [插件](../lantern/framework/plugin.py) · [JSON Lines](../lantern/plugin_host.py) |
| 在 DeepSeek Harness 中使用当前模型 | [安装与使用](../dsh/README.md) · [自动插拔](guides/DSH_INTEGRATION.md) | [注册](../dsh/lantern-plugin.mjs) · [提示词](../dsh/lib/guidance.mjs) · [模型通信](../dsh/lib/bridge.mjs) |
| 查找引用、核实来源或回放 | [证据与知识库](design/AGENT_KNOWLEDGE_ARCHITECTURE.md) | [证据索引](../lantern/framework/agents/evidence_index.py) · [状态存储](../lantern/framework/agents/state_store.py) |
| 修改模块、运行测试或查旧路径 | [架构与目录](design/ARCHITECTURE.md) · [代码与测试索引](../lantern/README.md#代码目录) | [功能清单](../lantern/architecture.py) · [目录检查](../lantern/tests/test_layout.py) |

## 沿研究主线阅读

1. [首轮选轴与取证](research/axes/AXIS_PROMPT_STUDY.md)区分漏问、答错记录和材料缺失。
2. [充分性、冗余和反证](research/axes/AXIS_SELECTION.md)说明什么条件下可以安全地少问一项。
3. [根据预测分歧设计新问题](research/axes/AXIS_GROWTH.md)研究如何找到原材料里没有的新观察条件。
4. [所有解释失效时核查共同前提](research/axes/SHARED_PREMISES.md)定位导致矛盾的最小记录组合，并设计独立核查。
5. [多种原因并存时的判断与精简](research/axes/PARTIAL_IDENTIFICATION.md)研究无法唯一归因时，怎样保留所有可行组合并减少提问。
6. [读完一项后动态选轴](research/axes/ADAPTIVE_AXES.md)推导什么时候可以停，什么时候值得再问，比较固定清单和按读数追问的成本。
7. [首选证据缺失后改选路径](research/axes/EVIDENCE_RECOVERY.md)区分材料缺失、前提撤回和证据冲突，研究预算有限时还可以恢复哪些判断。
8. [共同依赖与动态重规划](research/axes/CLIS_SELECTION.md)比较首轮选轴和取证中改道的代价，检验提前停止时答案会怎样受读取顺序影响。
9. [什么时候可以停止提问](research/axes/CLIS_STOPPING.md)通过有限取值范围、共同中间量和指定核查，区分能改变判断的读数和只能补充支持的读数。
10. [出现假设反例后，先问哪一项](research/axes/CLIS_QUESTIONING.md)从单轴翻转推导预算内的追问顺序，比较区分判断和查实冲突各需要多少证据。
11. [CLIS 给灯笼增加了什么](research/axes/CLIS_CONTRIBUTION.md)分别检验关系类型、证明路径与投影内试算复用的贡献。

投影如何分层组合，见[组合证明](research/projection/PROJECTION_COMPOSITION.md)、[读取成本](research/projection/PROJECTION_COST.md)、[首轮实验](research/projection/PROJECTION_STUDY.md)和[分层复核](research/projection/COMPOSITION_STUDY.md)。

## 复现实验

[研究代码与材料说明](../lantern/studies/README.md)列出入口、冻结协议、数据和生成物。数据出处与授权集中在[数据清单](../lantern/data/SOURCES.md)。

| 主题 | 记录 |
| --- | --- |
| 发现、学科约束与精简 | [候选发现](research/experiments/EXPERIMENTS.md) · [理论](research/experiments/THEORY.md) · [平衡](research/experiments/BALANCE.md) · [循环](research/experiments/CYCLES.md) |
| 盲点与迁移 | [共同盲区](research/experiments/AUDIT.md) · [迁移](research/experiments/TRANSFER.md) · [未来问题](research/experiments/FUTURE.md) |
| 机制反馈与复核 | [反馈](research/experiments/FEEDBACK.md) · [复核](research/experiments/REVIEW.md) · [预算](research/experiments/BUDGET.md) |
| 关系与条件 | [交互](research/experiments/INTERACTION.md) · [递归](research/experiments/RECURSION.md) · [条件精简](research/experiments/CONDITIONS.md) |
| 模型接入 | [Agnes 早期实测与离线回放](research/experiments/AGNES_EXPERIMENT.md) · [DSH 验收记录](project/M6_ACCEPTANCE.md) |

## 项目进度

以[当前路线](project/ROADMAP.md)和[系统复审](project/SYSTEM_AUDIT.md)为准。[通用 Agent 路线](project/GENERAL_AGENT_ROADMAP.md)保留早期设计背景，当前交付以可接入现有宿主的插件为主。

新文档按读者任务放入 `theory/`、`design/`、`guides/`、`research/` 或 `project/`，并在此处增加链接。已冻结的实验协议随研究程序保存，避免修改文档时意外改变实验依据。
