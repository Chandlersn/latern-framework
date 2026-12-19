# 灯笼认知框架

**给定一个问题，哪些原始观察足以让我们重新得到答案？** 灯笼把同一份材料放在灯芯，沿不同的维度提问。框架用已登记的学科原理连接各次观察，检查推导和来源，再尝试用更少的证据保住答案。换个问题，原先沉睡的维度可以再次被选中。

[框架与接口](lantern/README.md) · [设计与接入指南](lantern/FRAMEWORK.md) · [模型实调与离线回放](lantern/AGNES_EXPERIMENT.md)

## 运行架构

[![灯笼架构图。单次推理从目标反推到证据核查，可选的框架迭代会试用新维度并重新核查。连续提问可以复用原始观察。](lantern/architecture.svg)](lantern/architecture.svg)

从 [`app.run`](lantern/framework/engine.py) 开始，沿上方四步核查已有路径。需要补充观察或尝试其他推导时，使用 [`app.evolve`](lantern/framework/evolution.py)。模型可以[从原文提取证据或给候选规则排序](lantern/framework/adapters.py)，每个候选仍要通过领域规则的核查。

## 只够试一次，先试哪组维度

在虚构的图书调拨记录里，东区签收 6 箱，西区 5 箱。计算册数和归档页数都要用到箱数。封签还写着“最终签收合计 11 箱”。如果只让册数改用合计，页数仍需要两份分区数。**两条推导一起换，才有机会同时省下两个分区数。**

在仓库根目录运行以下命令。离线回放只依赖 Python 标准库，已用 Python 3.12 验证。

~~~sh
python -m lantern.agnes_experiment --mode minimal --split-rules
~~~

四种设置都得到 **132 册、3 页**。读取五项观察，最终保留签收册数、封签合计和每页行数三项。签收台与仓库仍是两处独立来源。

| 试用范围 | 复用纯运算 | 候选核查与最终复算 | 摘要重建 | 合计核查 | 搜索完成 |
|---|---|---:|---:|---:|---|
| 只试第一组 | 关 | 23 | 9 | 32 | 否 |
| 试完三组 | 关 | 43 | 16 | 59 | 是 |
| 只试第一组 | 开 | 12 | 9 | 21 | 否 |
| 试完三组 | 开 | 12 | 16 | **28** | 是 |

**在这个例子里，试完三组只需 28 次规则核查，比原先只试一组的 32 次还少。** 原因是多个方案都要做相同的计算。例如东区和西区的数量没有变化，求和只需核查一次。每个方案仍要检查来源和冲突，最终精简的结构还要独立复算。表中统计的是规则执行次数，耗时和模型请求数另计。

详见[试用顺序和最优性的边界](lantern/FRAMEWORK.md#只够试一次先试哪一组)、[如何声明纯运算](lantern/FRAMEWORK.md#在一次搜索中复用纯运算)和[四组实验记录](lantern/AGNES_EXPERIMENT.md#同一运算要核查几次)。

## 继续探索

| 目的 | 离线命令 |
|---|---|
| 比较不同搜索策略如何处理缺证和冲突 | `python -m lantern.agnes_experiment` |
| 对同一份材料连续换问题 | `python -m lantern.agnes_experiment --mode wake` |
| 为多个问题合选一组可复算的观察 | `python -m lantern.agnes_experiment --mode distill` |
| 运行完整测试 | `python -m unittest discover -s lantern -t . -p "test_*.py"` |

接入真实模型前请查看[配置](lantern/FRAMEWORK.md#agnes-模型配置)与[各模式的请求上限](lantern/AGNES_EXPERIMENT.md#复现)。实调可能产生费用。
