"""Canonical functional module map for Lantern.

The map is intentionally data-only so hosts, documentation checks and the CLI
can inspect the package boundary without importing the execution engine.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from fnmatch import fnmatchcase

from ._compat import MOVED


@dataclass(frozen=True)
class ArchitectureLayer:
    key: str
    name: str
    responsibility: str
    modules: tuple[str, ...]
    depends_on: tuple[str, ...] = ()
    status: str = "stable"

    def to_dict(self):
        return asdict(self)


LAYERS = (
    ArchitectureLayer(
        "foundation",
        "语义与数据契约",
        "定义轴、原则、规则、任务、观察、限制和结果等不可变值对象",
        ("lantern.core", "lantern.theory", "lantern.framework.contracts"),
        (),
    ),
    ArchitectureLayer(
        "kernel",
        "投影计算内核",
        "从目标反推可行路径，执行观察、规则验证、交叉、精简和回放",
        (
            "lantern.framework.bindings", "lantern.framework.engine",
            "lantern.framework.routes", "lantern.framework.retention",
        ),
        ("foundation",),
    ),
    ArchitectureLayer(
        "reasoning",
        "推理扩展模块",
        "提供反思、演化、关系、条件预算、前提审查和结构化复查能力",
        (
            "lantern.framework.reasoning.reflection", "lantern.framework.reasoning.evolution",
            "lantern.framework.reasoning.reduction", "lantern.framework.evaluation.relations",
            "lantern.framework.evaluation.interaction", "lantern.framework.evaluation.conditions",
            "lantern.framework.evaluation.budget", "lantern.framework.reasoning.premises",
            "lantern.framework.reasoning.preservation", "lantern.framework.reasoning.challenge",
            "lantern.framework.reasoning.contrast", "lantern.framework.reasoning.distillation",
            "lantern.framework.reasoning.followup", "lantern.framework.reasoning.joint",
            "lantern.framework.reasoning.session", "lantern.framework.operations.operation_candidates",
            "lantern.framework.operations.operation_catalog", "lantern.framework.operations.operation_triggers",
            "lantern.framework.evaluation.experiment_matrix", "lantern.framework.projection.projection_table",
            "lantern.framework.projection.decision_diagram", "lantern.framework.projection.projection_network",
            "lantern.framework.projection.network_session", "lantern.framework.projection.projection_planning",
        ),
        ("kernel",),
    ),
    ArchitectureLayer(
        "lifecycle",
        "Agent 生命周期与安全边界",
        "管理 Agent 状态、动态模块、权限、工具、轴质量、事件和本地 bundle",
        (
            "lantern.framework.agent",
            "lantern.framework.agents.agent_contracts", "lantern.framework.agents.runtime",
            "lantern.framework.agents.dynamic_modules", "lantern.framework.agents.axis_quality",
            "lantern.framework.agents.tool_runtime", "lantern.framework.agents.tool_schema",
            "lantern.framework.agents.state_store", "lantern.framework.operations.operation_activation",
            "lantern.framework.operations.operation_trials",
            "lantern.framework.agents.projection_proof", "lantern.framework.agents.coordination",
            "lantern.framework.agents.cooperative_projection",
        ),
        ("foundation", "kernel", "reasoning"),
    ),
    ArchitectureLayer(
        "plugin",
        "宿主插件与模型适配",
        "向宿主 Agent 暴露投影插件契约，接入结构化模型、证据索引和宿主材料",
        (
            "lantern.framework.plugin", "lantern.framework.providers.adapters",
            "lantern.framework.providers.agnes", "lantern.framework.agents.evidence_index",
        ),
        ("kernel", "lifecycle"),
    ),
    ArchitectureLayer(
        "knowledge",
        "CLIS 关系网",
        "人工确认概念与关系边，按共同依赖规划观察，复用本次试算并按预算追问，按行为结果复核与修订",
        ("lantern.framework.knowledge.*",),
        ("foundation", "kernel", "plugin", "lifecycle"),
        status="experimental",
    ),
    ArchitectureLayer(
        "host",
        "宿主入口",
        "提供 CLI 和 Python 导出，不把业务行动工具写入投影内核",
        ("lantern.cli", "lantern.plugin_host", "lantern.agnes", "lantern.architecture",
         "lantern._compat", "lantern.__main__", "lantern.__init__"),
        ("plugin", "lifecycle"),
    ),
    ArchitectureLayer(
        "research",
        "研究与兼容表面",
        "保留早期发现、实验、报告和数据接口，用于复现实验和渐进迁移",
        (
            "lantern.discovery", "lantern.discrete.*", "lantern.examples.*",
            "lantern.studies.*", "lantern.*_study", "lantern.data",
        ),
        ("foundation",),
        status="compatibility",
    ),
)


DEPENDENCY_RULES = (
    "foundation 不依赖宿主、网络或文件写入",
    "kernel 不直接读取环境变量、网络或宿主业务工具",
    "lifecycle 只通过显式契约装载动态模块和工具",
    "plugin 通过 reader、proposer 或 model provider 接收外部能力",
    "host 负责进程、命令行和外部 I/O，研究层不得反向依赖 host",
)


PUBLIC_ENTRYPOINTS = (
    "lantern.Lantern",
    "lantern.AgentRuntime",
    "lantern.ProjectionPlugin",
    "lantern.ProjectionRequest",
    "lantern.ProjectionResponse",
    "lantern.framework.knowledge.CLISGraph",
    "lantern.DynamicModuleManager",
    "lantern.OperationCatalog",
    "lantern.OperationActivationManager",
    "python -m lantern",
)


def architecture_manifest():
    """Return the architecture as JSON-compatible data."""
    return {
        "version": "1",
        "layers": [layer.to_dict() for layer in LAYERS],
        "dependency_rules": list(DEPENDENCY_RULES),
        "public_entrypoints": list(PUBLIC_ENTRYPOINTS),
    }


def layers_for(module):
    """Return the layer keys that claim a module name."""
    if not isinstance(module, str) or not module.strip():
        raise ValueError("module must be non-empty text")
    module = MOVED.get(module, module)
    result = []
    for layer in LAYERS:
        for pattern in layer.modules:
            if fnmatchcase(module, pattern):
                result.append(layer.key)
                break
    return tuple(result)


__all__ = ["ArchitectureLayer", "LAYERS", "DEPENDENCY_RULES", "PUBLIC_ENTRYPOINTS",
           "architecture_manifest", "layers_for"]
