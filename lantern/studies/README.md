# 研究程序与复现材料

从仓库根目录运行。实验脚本使用 `lantern.studies`，示例用 `lantern.examples`。安装版也包含读取原表、冻结协议和回放快照所需的文件。会改写研究报告或历史页面的命令在源码工作区运行。

| 场景 | 命令或文件 |
| --- | --- |
| 协作复核 | `python -m lantern.studies.coordination_study` |
| 多级投影 | [projection_study.py](projection_study.py) · [composition_study.py](composition_study.py) · [对照说明](../../docs/research/projection/COMPOSITION_STUDY.md) |
| 条件精简和预算 | [condition_study.py](condition_study.py) · [budget_study.py](budget_study.py) |
| 离线重放模型摘录 | `python -m lantern.studies.agnes_experiment --mode replay`，读取[合成工单回包](results/agnes_observations.json)，不请求模型 |
| DSH 提示词对照 | [工具与命令](../../dsh/README.md#验收方式) · [共同前提](../../docs/research/axes/SHARED_PREMISES.md) |

## 材料怎么分

- `../data/` 保存原始输入，见[数据出处与校验值](../data/SOURCES.md)。
- `protocols/` 保存实验前登记的 Markdown。部分程序核对原文摘要，移动目录不能改变协议文本。新方案使用新协议并保留旧记录。
- `results/` 保存已记录的 JSON 数据与回放输入。`publishing/`、`templates/` 保留早期报告生成器和模板。已有离线页面在仓库的 `work/`。
- [paths.py](paths.py)统一提供这些路径。研究程序不通过解析用户指南来取得运行材料。新增研究记录放到 [docs/research](../../docs/README.md)，测试放入对应的 `lantern/tests/` 子包。

## 冻结协议

| 研究范围 | 对应协议 |
| --- | --- |
| 反馈与复核 | [反馈](protocols/FEEDBACK_PROTOCOL.md) · [复核](protocols/REVIEW_PROTOCOL.md) · [跨组范围](protocols/SPAN_PROTOCOL.md) |
| 预算和多数判断 | [预算](protocols/BUDGET_PROTOCOL.md) · [多数判断](protocols/MAJORITY_PROTOCOL.md) |
| 交互与递归 | [交互](protocols/INTERACTION_PROTOCOL.md) · [递归](protocols/RECURSION_PROTOCOL.md) |
| 条件精简 | [条件精简](protocols/CONDITIONS_PROTOCOL.md) · [条件预算](protocols/CONDITION_BUDGET_PROTOCOL.md) |
| 多级投影 | [投影研究](protocols/PROJECTION_STUDY_PROTOCOL.md) |
