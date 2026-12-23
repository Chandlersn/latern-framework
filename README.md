# Lantern 灯笼框架

[理论原文](docs/theory/FOUNDATIONS.md) · [CLIS 关系语法](docs/theory/CLIS.md) · [快速运行](#从-cli-观察运行时) · [接入 DSH](dsh/README.md) · [文档导航](docs/README.md) · [代码目录](lantern/README.md#代码目录) · [当前研究](docs/research/axes/CLIS_CONTRIBUTION.md) · [路线图](docs/project/ROADMAP.md)

Lantern 的核心问题是

> 面对一个复杂主题，应该从哪些角度观察，怎样让不同角度互相校验，并用尽量少的观察保留足够可靠的结论？

它把这个问题实现成一个可审计的多维投影框架。Agent 负责行动和工具调用，Lantern 负责选择表示问题的轴、组织证据、发现轴之间的关系、验证候选维度，再把结果压缩成可以回到原始证据的最小结构。

## 先理解理论，再看代码

> 我发现，各科目分类框架所呈现的知识系统就像一个灯笼一般！

每门学科的学习路径像灯笼的一根骨架。越往深处走，专业分工越细。面对共同的难题，这些路径又可能重新汇聚。把问题放在灯芯上，沿途习得的知识就成了观察同一件事的不同角度。[《灯笼投影理论》](docs/theory/FOUNDATIONS.md)从这个直觉写到 Agent 怎样选轴、交叉验证和收拢判断。

传统 Agent loop 通常围绕行动轨迹组织。

    理解任务 → 规划步骤 → 调用工具 → 读取结果 → 修改计划 → 输出

Lantern 增加了一个位于行动 loop 之内的认知投影 loop。

    明确目标
        ↓
    选择领域轴和抽象指标
        ↓
    读取原始观察
        ↓
    沿不同轴投影
        ↓
    交叉关系并提出新维度
        ↓
    用原则、来源和反例验证
        ↓
    精简成最小充分结构
        ↓
    从原始观察重新投影
        ↓
    停止、追问或继续生长

Agent loop 决定下一步做什么，Lantern loop 决定当前问题应该如何被表示、比较和复算。两者可以组合。Lantern 也可以作为 ReAct、Plan-and-Execute 或图状态 Agent 的内层推理内核。

## 灯笼模型

灯笼是一个帮助理解框架的模型。

- **灯芯**是当前要解析的信息点或任务目标。
- **骨架**由可观察轴、概念关系、学科原则、运算规则和证据来源组成。
- **光线**是把同一个信息点投影到某个轴后得到的观察、解释或候选结果。
- **交叉点**是多个投影对齐到同一对象或过程后形成的关系。关系之间再次投影，就会出现更高层的关系候选。
- **灯罩**是预算、权限、来源范围、验证条件和停止规则。它限制光线的有效范围。
- **收拢**是经过验证和精简后，用较少轴保留原结论的过程。

提出者用第二个“无”形容复杂知识融会贯通后，最简与最杂可以同时存在的认知状态。工程上从中取出一个可检验的目标，让当前判断尽量简洁，同时保留回到原始材料、重新展开关系的路径。

## 从读数到判断

“甲表显示 0”和“开关真值为 0”之间，隐含着“这次可以采信甲表”的前提。即使原文摘录完全正确，这一步仍可能出错。

[CLIS](docs/theory/CLIS.md) 用有情境、有边界、能验算的关系边记录这一步。观察轴负责提问，关系网提供推理依据，灯笼把本次实际用到的关系写进证据路径。若行为结果与预测冲突，先检查哪些路径共用同一条边、读数或原件。修订经人工确认后，再用原材料重算。

运行 `python -m lantern.examples.clis_demo` 可预览候选单。加 `--review` 可在终端分两次审阅合成示例的建图与修订。默认不写入文件。

## 维度怎样产生

**先问这次要判断什么，再决定从哪些角度观察。** 在 DSH 里，[系统提示词](dsh/README.md#从用户问题生成第一批轴)引导宿主从问题提出可核查的追问，合并重复读数，保留可能改变判断的证据。插件把选中的问题作为本次投影的观察轴。换一个目标，同一份材料也可以生成不同的初始骨架。

已有人工确认的关系网时，还能在提问前比较候选路径。假设甲乙共用原件，甲丙共用编码原理。若希望撤掉其中任何一项后仍有路可查，乙丙可能比先选最便宜的甲更合适。[选轴研究](docs/research/axes/CLIS_SELECTION.md)给出判据、代价与反例。运行 `python -m lantern.examples.clis_demo --selection --review` 可亲自审阅示例，观察优先顺序和证据缺失后的变化。

取证过程中，若丙缺失，乙和甲都只能回到同一份原件。Python 宿主可以用 `graph.project(..., plan=plan, adaptive=True)` 让框架按剩余预算重新安排下一问。已读材料只收一次费用，仍保留在证据路径中。提前停止可能让回答依赖先读到了哪一份记录，因此还要看 `trial.comparison.pending_checks` 中有哪些核查尚未完成。

**有了答案，还要不要追问？** 假如乙只记录开机事件，甲显示“开”时，乙最多增加一份支持。甲显示“关”时，乙却可能推翻判断。宿主能明确未读项的取值范围时，可用 [`StopPolicy`](docs/research/axes/CLIS_STOPPING.md) 在本地试算。只要仍可能发生冲突，或用户指定的读数尚未取得，就不能据此提前停。试算结果不算证据。

**如果需要追问，先查哪一项？** 只看下一问的费用，可能读到一半就没钱核对关键原件。Python 宿主可选用 [`next_question="budget"`](docs/research/axes/CLIS_QUESTIONING.md)，比较不同首问后能否在预算内排除反例或查实冲突。内核每次只采纳下一问，再根据实际读数重新判断。默认保留原路径顺序。

**CLIS 改变了什么？** 在 270 对同条件合成投影里，直接登记相同规则与通过 CLIS 选边的结果一致。关系类型改变了行为验算失败后的复核问题。保留证明路径还能帮助规划器判断应查哪份原件。投影内的重复试算可用 `reuse_cases=True` 单独开启。详见[分开检验三项贡献的对照实验](docs/research/axes/CLIS_CONTRIBUTION.md)。

当临时观察需要发展成可复用的推导关系时，候选维度还需满足以下条件。

1. 已登记的学科原则或运算关系。
2. 同一对象、过程或材料版本上的可对齐观察。
3. 明确的输入、输出、适用条件和反驳条件。
4. 可以在新材料上复算的验证路径。
5. 与当前目标相关的收益，以及读取和核查成本。

因此，维度生成是一种受约束的发散。

    已有轴和事实
        + 学科规则
        + 交叉缺口
        → 候选新轴或新关系
        → 独立验证
        → 接纳、休眠或撤回

框架允许多个轴单独没有预测力，却在同一对象上交叉后产生有意义的关系。交叉必须使用配对材料或同一过程的联合记录，只有各自的统计摘要不能凭空生成联合关系。

## 横向领域与纵向指标

灯笼骨架可以用两层索引理解。

| 层 | 作用 | 示例 |
|---|---|---|
| 横向领域轴 | 缩小知识来源和可用规则的范围 | 社会、经济、政治、计算机、人工智能、物理 |
| 纵向抽象指标 | 让不同领域共享可迁移的提问方向 | 时间、空间、本质、因果、矛盾、边界、尺度、主体 |

横向领域回答当前问题属于哪组知识，纵向指标回答准备从哪个角度切入。二者交叉后才形成一次具体投影，例如经济领域的时间轴、货币载体轴或因果轴。

当前代码已经具备动态轴目录、模块贡献轴、按任务选择轴和领域快照。轴质量反馈、带先验的分层评分、生命周期建议和显式质量门控已经落地，横纵经纬网的完整自动检索与真实反馈校准仍属于后续迭代。

## 发散与收敛如何交替

Lantern 把一次思考拆成两个方向。

- **发散**会扩大候选表示。它尝试更多投影轴、竞争路径、交叉关系和可反驳问题。
- **收敛**会压缩候选表示。它检查来源、适用条件、反例、预算和结果差异，精简掉不能改变结论的轴。
- **复算**会把收敛结果放回原始观察重新推导，避免把中间结论当成新事实。
- **停止**会检查目标是否已回答，以及继续投影的预期收益是否值得付出成本。

因此，框架的目标不是维度越多越好。目标是找到轴数量、证据覆盖、验证强度和资源成本之间的平衡。

## 与常见 Agent Loop 的差异

下面比较的是每类 loop 的主要控制对象。具体产品可以把多种机制组合在一起。

| Loop 类型 | 主要控制对象 | 常见路径 | Lantern 增加的机制 |
|---|---|---|---|
| ReAct 类 | 行动轨迹 | 思考、调用工具、观察、继续思考 | 把观察登记为轴，把不同观察投影到同一对象，检查交叉关系和证据来源 |
| Plan-and-Execute 类 | 任务步骤 | 先生成计划，再执行步骤，失败后重规划 | 计划不是固定清单，而是从目标反推可达路径，并按读取成本和验证缺口重选轴 |
| Reflexion 或 Self-Refine 类 | 回答质量 | 生成回答、批评回答、依据反馈改写 | 反馈可以改变候选轴、追问和投影路径，结论必须从原始观察重新复算 |
| 图状态或工作流类 | 状态转移 | 节点、边、持久化状态、条件分支 | 把轴、规则、来源和关系身份显式化，状态变化之外还检查投影快照是否过期 |
| RAG 或检索回路 | 证据召回 | 检索片段、生成回答、附加引用 | 把证据视为有成本的观察，比较竞争路径，验证缺失字段，并精简可复用的观察集合 |
| 多 Agent 辩论或投票 | 角色意见 | 多个角色独立回答、互评或投票 | 让 Agent 分工到不同轴和验证任务，交叉共享来源与条件，避免只用票数代表证据 |
| Lantern 投影 loop | 问题表示和证据结构 | 选轴、观察、投影、交叉、生成候选、验证、精简、复算 | 同时管理维度生长、关系身份、来源范围、预算、模块代次和最小充分结构 |

一个简化的分层关系如下。

    外层 Agent Runtime
    ├─ understand
    ├─ plan
    ├─ authorize
    ├─ act
    ├─ observe
    └─ verify / pause

    内层 Lantern
    ├─ 目标反推
    ├─ 轴选择
    ├─ 观察与投影
    ├─ 交叉与新维度候选
    ├─ 原则和来源核查
    ├─ 精简与复算
    └─ 追问或停止

Lantern 不取代行动 loop。它提供的是行动 loop 通常没有显式表达的表示层和证据层。

## 知识库是投影证据层

在 Lantern 里，知识库首先保存对投影过程和结果的证据描述。它不是未经区分的答案仓库，也不把模型生成的解释直接当作事实。

知识库至少分成四层。

- **证据账本**保存原始材料、观察值、来源、对象范围、材料版本、时间范围和不确定性。
- **投影索引**保存某次任务使用了哪些轴、规则、模型版本和模块快照。
- **派生关系**保存结果依赖哪些观察、原则、运算、适用条件和验证步骤。
- **回放记录**保存结果指纹、冲突、缺口、用户反馈和重新投影的原因。

数据流可以写成下面的形式。

    原始材料
        ↓
    EvidenceRecord 证据描述
        ↓
    Axis projection 轴投影
        ↓
    ProjectionRecord 投影记录
        ↓
    Relation / Claim 派生关系或候选结论
        ↓
    Result 可回放结果

只有当派生结论能够指回证据描述、规则和验证记录时，它才可以进入可复用结构。语义相似的文本、一次对话摘要或模型的自由联想只能作为待审候选。

轴的活动状态和证据的有效状态需要分开。

- 当前任务需要的轴处于活动状态。
- 暂时没有作用的轴进入休眠状态，来源和版本仍然保留。
- 已有证据被新材料替代时，旧记录进入 superseded，而不是被覆盖。
- 证据发生冲突时，记录进入 contradicted 或 pending，不能自动合并。
- 经过验证的派生关系可以再次被投影，但必须保留它依赖的原始证据。

因此，知识库的主要价值是让 Agent 能够回答“这个结果是如何得到的，依赖哪些观察，在哪个范围成立，以及换一个问题时哪些证据可以重新使用”。它支持知识唤醒，却不代替证据核查。

## 多 Agent 协同方式

灯笼结构天然支持按轴分工。

1. 领域 Agent 负责一个横向知识域。
2. 观察 Agent 负责从材料读取指定轴。
3. 关系 Agent 负责交叉和关系之间的投影。
4. 验证 Agent 负责来源、适用条件和反例。
5. 精简 Agent 负责比较轴数量、覆盖率和成本。
6. 汇聚 Agent 负责生成可回放的最终投影记录。

协同结果必须回到同一对象、材料版本和来源范围中。只有共享身份和证据边界，多个 Agent 的输出才可以组合。当前仓库提供单进程 Agent Runtime 和动态模块边界，多 Agent 调度器仍在路线图中。

## 理论到代码的映射

| 理论概念 | 当前实现 |
|---|---|
| 灯芯和任务目标 | Task、AgentTask |
| 观察轴 | Axis、AxisSpec、DynamicAxisCatalog |
| 学科原则 | Principle、Schema |
| 规则和运算 | Rule、Operator、bindings |
| 目标反推 | Lantern.plan、routes |
| 一次投影 | Lantern.run、AgentRuntime.project |
| 结构审视 | reflection、evolution |
| 精简和复算 | reduction、retention |
| 关系的二次投影 | interaction、relations |
| 条件候选预算 | conditions、budget、ReviewBatch.link |
| 动态骨架 | DynamicModuleManager、DSH lifecycle |
| 可回放身份 | candidate、source、batch、path、question fingerprints |
| 投影证据和跨任务索引 | EvidenceRecord、DerivedClaim、EvidenceIndex、AgentState.evidence、AgentState.claims |
| 轴与规则来源契约 | AxisSpec、RuleSpec、DynamicAxisCatalog、DynamicRuleCatalog |
| 轴质量反馈 | AxisFeedback、AxisQuality、AxisQualityPolicy、AxisQualityStore |
| 运行时状态 | AgentState、AgentEvent、JsonStateStore |

## 从 CLI 观察运行时

项目使用 Python 3.10 及以上版本，核心代码只依赖标准库。请在仓库根目录执行。没有安装项目时，可以在终端使用 `uv run python -m lantern`，它不要求联网安装依赖。

    python -m lantern --help
    python -m lantern init --workspace . --state-dir .lantern/cli
    python -m lantern modules --workspace . --state-dir .lantern/cli
    python -m lantern approve --workspace . --state-dir .lantern/cli --actor local-user
    python -m lantern run --workspace . --state-dir .lantern/cli --path . --actor local-user
    python -m lantern status --workspace . --state-dir .lantern/cli
    python -m lantern project --axis amount="what is the amount" --goal amount --fact amount=3
    uv run python -m lantern model-project --workspace . --document source=README.md --axis summary="what is this document about" --goal summary --model agnes-3.0-flash
    uv run python -m lantern architecture
    '{"operation":"describe"}' | uv run python -m lantern.plugin_host

CLI 提供只读 workspace 工具、本地确定性投影和 Agnes 结构化模型投影。模型调用前需要设置 `AGNES_API_KEY`，或者在 Windows 终端运行 `python -m lantern.agnes configure`。模型只读取显式文档并返回结构化观察，结果仍经过 Lantern 核查。审批记录会保存供审计，跨进程恢复默认重新授权。保存 bundle 的命令会在安全边界卸载活动模块。

Lantern 也可以作为投影插件装载到现有 Agent。宿主 Agent 提供任务、材料、模型和权限，插件返回带证据链、核查结果和可回放 bundle 的结构化响应。详见 [Projection Plugin 接入文档](docs/guides/PLUGIN.md)。

## 模型在框架中的位置

模型可以提取证据、排序候选规则和提出追问。模型输出先进入候选层，再经过 schema、原则、来源、适用条件和结果验证。它不能直接写入正式 Rule、Axis 评分或 Agent 状态。

    python -m lantern.agnes check --model agnes-3.0-flash

## 测试与文档

    uv run --no-project python -m unittest discover -s lantern/tests -t . -p "test_*.py" -q
    python -m compileall -q lantern
    git diff --check

- [框架与 Agent 详细接入指南](lantern/README.md)
- [架构与模块规范](docs/design/ARCHITECTURE.md)
- [从哲学到工程应用](docs/design/PHILOSOPHY_TO_ENGINEERING.md)
- [理论实验与交叉关系](docs/research/experiments/THEORY.md)
- [设计与接入指南](docs/guides/FRAMEWORK.md)
- [投影如何递归组合](docs/research/projection/PROJECTION_COMPOSITION.md) · [选问成本的数学论证](docs/research/projection/PROJECTION_COST.md) · [分层复核实测](docs/research/projection/COMPOSITION_STUDY.md)
- [Agent 知识库架构](docs/design/AGENT_KNOWLEDGE_ARCHITECTURE.md)
- [Agent 投影桥](docs/design/AGENT_PROJECTION_BRIDGE.md)
- [DSH 自动插拔接入](docs/guides/DSH_INTEGRATION.md)
- [DeepSeek Harness 可链接插件](dsh/README.md)
- [通用 Agent 路线](docs/project/GENERAL_AGENT_ROADMAP.md)
- [系统自审与迭代计划](docs/project/SYSTEM_AUDIT.md)

## 当前边界

Lantern 目前是通用 Agent 的认知投影内核和只读运行时骨架。它已经能表达轴、规则、证据、预算、动态模块和可回放状态。它还没有把写工具、外部身份验证、多 Agent 调度、轴质量自动学习和固定数据集评估纳入默认路径。生产接入应优先保持来源、权限、模块代次和结果指纹可回放。
