"""Compatibility facade for the split Agent runtime modules.

New code can import the focused modules directly.  This facade keeps the
original ``lantern.framework.agent`` import path stable.
"""

from ..core import Axis
from .agent_contracts import (
    ActionProposal, ActionResult, AgentEvent, AgentState, AgentTask, AxisSpec, RuleSpec,
    DerivedClaim, DynamicModuleInfo, DynamicModuleSnapshot, DynamicModuleSpec, EvidenceRecord, ModuleEvent,
    ProjectionRecord, ToolSpec,
)
from .contracts import Rule
from .evidence_index import EvidenceIndex
from .axis_quality import AxisFeedback, AxisQuality, AxisQualityPolicy, AxisQualityStore
from .dynamic_modules import DynamicAxisCatalog, DynamicModuleManager, DynamicRuleCatalog
from .runtime import AgentRuntime
from .state_store import JsonStateStore
from .tool_runtime import ReadOnlyToolRegistry

__all__ = [
    "Axis", "Rule",
    "AgentTask", "ToolSpec", "DynamicModuleSpec", "ModuleEvent",
    "DynamicModuleInfo", "DynamicModuleSnapshot", "ActionProposal",
    "ActionResult", "AgentEvent", "AgentState", "AxisSpec", "AxisFeedback", "AxisQuality", "AxisQualityPolicy", "AxisQualityStore", "EvidenceRecord", "DerivedClaim", "RuleSpec", "EvidenceIndex", "ProjectionRecord", "ReadOnlyToolRegistry",
    "DynamicAxisCatalog", "DynamicRuleCatalog", "DynamicModuleManager",
    "AgentRuntime", "JsonStateStore",
]
