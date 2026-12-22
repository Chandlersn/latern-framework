# 候选运算如何休眠、唤醒与激活

一个新运算可以答对自己的问题，同时破坏旧答案。例如，用流入减去流出算出的净变化正确，但它与原本可用的报表值冲突。若报表值是必保目标，框架应当保留冲突，等待材料更新后再试。

[领域登记表](../../lantern/framework/operations/operation_catalog.py)限制可生成的候选。[试用](../../lantern/framework/operations/operation_trials.py)分别记录新增收益和旧目标损失。[激活管理器](../../lantern/framework/operations/operation_activation.py)管理试用历史、唤醒、版本激活和撤回。所有工厂都由本地宿主提供。DSH 的 `review_operation` 只做静态审查。

## 从分歧到复算

下面是一个可独立运行的 Python 示例。示例手工提供触发记录和合成材料。实际使用时可以通过 `triggers_from_findings` 或 `triggers_from_reduction` 从已记录的结构缺口生成触发记录。

```python
from dataclasses import replace
from tempfile import TemporaryDirectory
from lantern import (Axis, Field, JsonStateStore, Lantern, OperationActivationManager,
                     OperationBinding, OperationCatalog, OperationTrigger, PartitionIdentity,
                     Principle, Rule, Task, generate_candidates)

p = Principle("balance", "算术", "净变化等于流入减去流出", "同一时段及单位",
              "加回流出应还原流入", "还原值不同", "整数减法定义")
fields = {"incoming": Field("件", "流入", "本期"),
          "outgoing": Field("件", "流出", "本期")}
net = Field("件", "net", "本期")

def difference(c):
    return Rule(c.key, c.input_keys, "net", "净变化多少", c.principle,
                lambda v: v["incoming"] - v["outgoing"],
                lambda v, y: y + v["outgoing"] == v["incoming"],
                operator="difference", field=net)

entry = OperationBinding(p, "difference", tuple(fields.items()), net, difference)
catalog = OperationCatalog("ledger-1", (entry,))
prior = Rule("check", ("net",), "reported", "报表是否与净变化相符", p,
             lambda v: v["net"], lambda v, y: y == v["net"])
base = Lantern(tuple(Axis(k, k) for k in (*fields, "net", "reported")), (prior,), version="v0")
policy = dict(catalog=catalog, protected=("reported",))
manager = OperationActivationManager(base, **policy)

fit = PartitionIdentity("原始记录", "1", "fit-1")
val = PartitionIdentity("核对记录", "1", "val-1")
trigger = OperationTrigger("projection_collision", "net", "observation-7")
item, = generate_candidates((trigger,), fields, catalog, (fit, val))
assert item.accepted
samples = {
    fit: {"a": ({"incoming": 7, "outgoing": 3, "reported": 4}, 4)},
    val: {"b": ({"incoming": 6, "outgoing": 3, "reported": 8}, 3)},
}
first = manager.trial(item.candidate, difference, samples)
assert first.status == "dormant"
failed, = manager.dormant
assert failed.gains == (1, 1)
assert failed.issues[0].reason == "protected_regression"

with TemporaryDirectory() as root:
    store = JsonStateStore(root)
    store.save("operations", manager.export_bundle())
    restored = OperationActivationManager.restore_bundle(
        base, store.load("operations"), {}, **policy)

# 新版报表已经核实为 3 件。原反例依然保留。
revised = PartitionIdentity("核对记录", "2", "val-2")
updated = {fit: samples[fit],
           revised: {"b2": ({"incoming": 6, "outgoing": 3, "reported": 3}, 3)}}
passed = restored.wake(failed.digest, (fit, revised), updated)
assert passed.status == "validated" and not restored.dormant
assert restored.history[0] == failed and restored.generation == 0
restored.activate(passed, difference, version="v1")

# 重建活动版本时必须由本地重新提供原提案、工厂和材料。
registry = {"v1": (replace(item.candidate, partitions=(fit, revised)), difference, updated)}
replay = OperationActivationManager.restore_bundle(
    base, restored.export_bundle(), registry, **policy)
answer = replay.active_domain("v1").run(Task("下一条", ("net",)), {"incoming": 9, "outgoing": 2})
assert answer.answers == {"net": 7}
```

## 结果如何解释

- **登记**　`OperationCatalog` 核对原理全文、模板、输入键与顺序、字段角色、单位、对象范围、输出和本地工厂。候选携带目录指纹。调换目录条目顺序不影响指纹。修改可执行代码时由宿主主动更新目录版本，指纹不包含回调实现。
- **试用**　`protected` 是宿主在初始领域中指定的目标。每个目标在拟合和验证分区各需至少一个可回答的基线样本。已有答案丢失、被改变或失去已建立的交叉核实会留下 `protected_regression`。整组没有基线可比较会留下 `protected_uncovered`。两种情况都阻止激活。
- **休眠**　`history` 保存成功和失败的试用。每条记录包含候选、父版本、分区收益、原因和材料摘要。`sample_ref` 是样本摘要，实际内容由宿主保管。`dormant` 仅列出有效父版本下每种运算最近一次仍在休眠的记录。
- **唤醒**　宿主收到新材料后调用 `wake`。至少一个失败分区要包含此前未见的相关材料，并更新分区身份。只换编号、重排、复制、删掉反例、修改无关字段均不足以唤醒。通过后仍需显式 `activate`。同一运算重新试用失败会使旧审批失效。
- **恢复**　`lantern.operations.v2` 不保存原始行、工厂或可用审批。回读要求匹配基础领域、目录及保护策略。已激活版本逐个重新试用，历史反例只用于定位和复查。撤回父版本将连带撤回其后代，旧版本可通过 `resolve` 回看。缺少策略和试用历史的旧快照需要宿主用原材料重新试用。
- **适用范围**　未配置目录时，旧的 Python 调用仍可试用宿主直接提供的未绑定提案。目录绑定的候选不可退回这条路径。目录和分区声明的真实性由宿主负责。材料摘要可用于匹配和检查一致性，无法验证外部学科依据或数据来源。

在仓库根目录执行 `python -m unittest lantern.tests.operations.test_operation_lifecycle -v`，可复现[反例、独立进程唤醒和多级继承测试](../../lantern/tests/operations/test_operation_lifecycle.py)。
