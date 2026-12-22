"""Compatibility facade for the split Agent runtime modules.

New code can import the focused modules directly.  This facade keeps the
original ``lantern.framework.agent`` import path stable.
"""

from ..core import Axis
from .agents.agent_contracts import (
    ActionProposal, ActionResult, AgentEvent, AgentState, AgentTask, AxisSpec, RuleSpec,
    DerivedClaim, DynamicModuleInfo, DynamicModuleSnapshot, DynamicModuleSpec, EvidenceRecord, ModuleEvent,
    ProjectionRecord, ToolSpec,
)
from .contracts import Rule
from .agents.evidence_index import EvidenceIndex
from .agents.axis_quality import AxisFeedback, AxisQuality, AxisQualityPolicy, AxisQualityStore
from .agents.dynamic_modules import DynamicAxisCatalog, DynamicModuleManager, DynamicRuleCatalog
from .agents.runtime import AgentRuntime
from .agents.state_store import JsonStateStore
from .agents.tool_runtime import ReadOnlyToolRegistry

__all__ = [
    "Axis", "Rule",
    "AgentTask", "ToolSpec", "DynamicModuleSpec", "ModuleEvent",
    "DynamicModuleInfo", "DynamicModuleSnapshot", "ActionProposal",
    "ActionResult", "AgentEvent", "AgentState", "AxisSpec", "AxisFeedback", "AxisQuality", "AxisQualityPolicy", "AxisQualityStore", "EvidenceRecord", "DerivedClaim", "RuleSpec", "EvidenceIndex", "ProjectionRecord", "ReadOnlyToolRegistry",
    "DynamicAxisCatalog", "DynamicRuleCatalog", "DynamicModuleManager",
    "AgentRuntime", "JsonStateStore",
]
