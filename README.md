# Lantern 灯笼认知框架

Lantern 是一个可审计的多维投影框架。它把一个问题拆成可观察的轴、可登记的规则和可复算的证据路径，再由引擎完成观察、投影、交叉核查、追问、精简与复算。框架允许新维度在已有原则和证据缺口上产生，模型输出只作为候选数据，不能直接改写正式规则。

当前仓库包含四层能力。

| 层 | 作用 | 入口 |
|---|---|---|
| Lantern 内核 | 领域建模、目标反推、规则验证、结果审计 | lantern/framework/engine.py |
| Agent Runtime | 任务状态、权限、行动提案、事件流、投影桥 | lantern/framework/runtime.py |
| DSH 动态能力 | 模块发现、按需插入、休眠、卸载、版本快照和审批 | lantern/framework/dynamic_modules.py |
| CLI | 以只读工作区工具演示 Agent 的初始化、审批、执行和恢复 | python -m lantern |

## 运行架构

[![Lantern 运行架构](lantern/architecture.svg)](lantern/architecture.svg)

一次投影遵循下面的闭环。

    目标反推
        ↓
    观察与证据登记
        ↓
    规则投影与交叉核查
        ↓
    验证、审计与结果
        ↓
    缺口追问或结构精简
        ↓
    重新投影并复算

当动态能力在投影期间发生插拔、休眠或热替换时，运行时会标记结果为过期并暂停，等待新的模块快照。这样，能力变化不会被静默混入旧结论。

## 从 CLI 开始

项目使用 Python 3.10 及以上版本，核心代码只依赖标准库。请在仓库根目录执行。

    python -m lantern --help
    python -m lantern init --workspace . --state-dir .lantern/cli
    python -m lantern modules --workspace . --state-dir .lantern/cli
    python -m lantern approve --workspace . --state-dir .lantern/cli --actor local-user
    python -m lantern run --workspace . --state-dir .lantern/cli --path . --actor local-user
    python -m lantern status --workspace . --state-dir .lantern/cli

CLI 当前只提供 workspace.list 只读工具。模块必须经过显式审批才可以使用，审批记录会随 Agent bundle 保存供审计，但跨进程恢复默认重新要求授权，所以 run 命令也要提供 actor。保存 bundle 的命令会在安全边界卸载当前活动模块，避免下一次进程无审批复用活动能力。--no-approval 只适合本地实验，不应当作为生产授权策略。

## 核心流程

Lantern 的一次运行从 Task 和事实或读取器开始。

1. 反推目标需要哪些原始观察。
2. 选择在预算内可达的路径。
3. 只读取声明过的轴，并记录来源与成本。
4. 运行已登记的规则，检查适用条件、竞争路径和验证结果。
5. 通过审计记录暴露缺口，必要时提出下一步问题。
6. 在结构变化后重新计算，而不是沿用旧的中间值。
7. 在满足目标、证据或资源边界时停止。

领域扩展使用已有的 Principle、Operator 和 Rule。新轴需要明确问题和成本，新规则需要明确输入、输出、适用条件、推导函数、验证函数和依据。框架不会因为模型提出了一个名称，就把它当成已验证的学科维度。

## 通用 Agent 与 DSH

通用 Agent 的主要对象如下。

- AgentTask 描述目标、工作区、权限和预算。
- ToolSpec 描述工具的输入输出 schema、权限、成本、超时和副作用。
- ReadOnlyToolRegistry 只注册通过 schema 校验的只读工具。
- DynamicModuleSpec 声明模块版本、依赖、能力、工具、轴、规则、来源、成本和风险。
- DynamicModuleManager 管理 discovered、pending、active、dormant、unplugged 等生命周期。
- AgentRuntime.project 把按需唤醒、轴与规则快照、Lantern 投影、过期检测和事件记录接成一个运行时事务。
- JsonStateStore 保存和恢复经过验证的 Agent 与模块 bundle。

模块可以贡献工具、轴和规则，但当前接口不允许模块直接写工作区、修改正式答案或写入长期记忆。写能力需要独立的授权、回滚和审计协议。

## 模型适配

lantern/framework/adapters.py 提供文本读取和模型候选提议接口。模型可以帮助提取证据、排序候选规则或提出缺口问题，返回值仍要经过本地 schema、规则适用条件和结果验证。

Agnes 入口提供真实模型的最小自检。

    python -m lantern.agnes check --model agnes-3.0-flash

普通框架调用默认可以离线运行。模型密钥、服务地址和真实请求记录请放在本地环境中，不要提交到仓库。

## 测试与质量门槛

测试文件统一放在 lantern/tests，避免测试模块和运行时模块混在同一层。

    uv run --no-project python -m unittest discover -s lantern/tests -t . -p "test_*.py" -q
    python -m compileall -q lantern

当前测试套件覆盖框架内核、预算与条件身份、Agent 状态机、DSH 插拔、CLI 和状态恢复，共 496 项测试。提交前还应执行下面的检查。

    git diff --check

## 文档导航

- [框架与 Agent 详细指南](lantern/README.md)
- [设计与接入指南](lantern/FRAMEWORK.md)
- [Agent 知识库架构](lantern/AGENT_KNOWLEDGE_ARCHITECTURE.md)
- [Agent 投影桥](lantern/AGENT_PROJECTION_BRIDGE.md)
- [DSH 自动插拔接入](lantern/DSH_INTEGRATION.md)
- [条件预算与身份绑定协议](lantern/CONDITION_BUDGET_PROTOCOL.md)
- [通用 Agent 路线](lantern/GENERAL_AGENT_ROADMAP.md)
- [系统自审与迭代计划](lantern/SYSTEM_AUDIT.md)
- [下一步推理路线](lantern/ROADMAP.md)
- [模型实调与离线回放](lantern/AGNES_EXPERIMENT.md)

## 当前边界

Lantern 现在是通用 Agent 的可审计推理内核和只读运行时骨架，尚不是完整的代码执行 Agent。外部身份验证、写工具、Git 操作、多 Agent 调度和固定数据集评估仍属于后续接入范围。生产接入应优先保持证据来源、模块代次、权限边界和结果指纹可回放。
