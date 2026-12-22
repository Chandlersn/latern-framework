"""One task, one subject revision and a reusable set of grounded operations."""

from .._compat import expose_previous_imports as _expose_previous_imports
from ..core import Axis
from ..theory import Field, Principle, Schema
from .providers.adapters import ModelProposer, TextReader
from .providers.agnes import AgnesClient, AgnesError
from .bindings import Operator, compose, schema_rules, synthesize
from .contracts import (
    SearchResult, stop_reason, PartitionIdentity, partition_independence, Comparison, Cycle,
    DimensionHypothesis, DimensionRequest, EvidenceQuestion, Finding, Focus, FollowUp,
    FrontierPoint, Gap, GoalAudit, Limits, Memory, Observation, Plan, Premise, PremiseFinding,
    PremisePath, PremiseReport, PremiseRequirement, Proposal, Reflection, Result, Review, Route,
    RouteReview, Rule, Selection, Step, Task, Trial,
)
from .engine import Lantern
from .reasoning.challenge import Challenge, Exclusion, Withdrawal
from .reasoning.contrast import Contrast, ContrastStep, InquiryGap, Investigation
from .reasoning.distillation import Distillation, Omission
from .reasoning.evolution import Evolution
from .reasoning.preservation import PremiseGap, Preservation
from .reasoning.reduction import Block, Reduction, Structure
from .reasoning.session import InquirySession
from .evaluation.budget import (
    ConditionReviewLink, ReviewBatch, ReviewHistory, ReviewOffer, ReviewPlan, ReviewPolicy,
    ReviewRun,
)
from .evaluation.interaction import InteractionReport, Recut, RiskTable
from .evaluation.relations import OrderCheck, RelationAxis
from .agents.agent_contracts import (
    ActionProposal, ActionResult, AgentEvent, AgentState, AgentTask, DynamicModuleInfo,
    DynamicModuleSnapshot, DynamicModuleSpec, AxisSpec, DerivedClaim, EvidenceRecord, ModuleEvent,
    ProjectionRecord, RuleSpec, ToolSpec,
)
from .agents.dynamic_modules import DynamicAxisCatalog, DynamicModuleManager, DynamicRuleCatalog
from .agents.evidence_index import EvidenceIndex
from .agents.axis_quality import AxisFeedback, AxisQuality, AxisQualityPolicy, AxisQualityStore
from .agents.runtime import AgentRuntime
from .agents.state_store import JsonStateStore
from .agents.tool_runtime import ReadOnlyToolRegistry
from .plugin import PluginManifest, ProjectionPlugin, ProjectionRequest, ProjectionResponse
from .evaluation.conditions import (
    ConditionCandidate, ConditionExecution, ConditionGroup, ConditionOutcome, ConditionPlan,
    ConditionReduction, ConditionSession, ConditionTree, condition_candidate, calibrate_candidate,
    plan_conditions, reduce_conditions,
)
from .operations.operation_candidates import (
    APPROVED_TEMPLATES, OperationCandidate, OperationCandidateReview, review_candidate,
)
from .operations.operation_triggers import (
    TRIGGER_TEMPLATES, OperationTrigger, TriggeredCandidate, triggers_from_findings,
    triggers_from_reduction, generate_candidates, grade_candidate, benefit_eligible,
)
from .operations.operation_catalog import OperationBinding, OperationCatalog
from .operations.operation_activation import ActivationRecord, OperationActivationManager
from .agents.coordination import coordinate_projections
from .agents.cooperative_projection import ReprojectionSession
from .projection.projection_table import ProjectionSupport, ProjectionTable
from .projection.projection_network import NetworkReview, ProjectionNetwork, ProjectionNode
from .projection.network_session import NetworkExecution, NetworkSession
from .evaluation.experiment_matrix import (
    PARTITION_ROLES, ExperimentSplit, StrategyResult, StrategyScore, ExperimentMatrix,
)

__all__ = [
    "SearchResult", "stop_reason", "PartitionIdentity", "partition_independence", "Axis", "Field",
    "Principle", "Schema", "Lantern", "Task", "Rule", "Limits", "Operator", "compose",
    "schema_rules", "Observation", "Proposal", "Review", "Cycle", "Result", "Memory", "Selection",
    "Plan", "Step", "TextReader", "ModelProposer", "Gap", "GoalAudit", "Route", "Premise",
    "PremiseFinding", "PremisePath", "PremiseReport", "PremiseRequirement", "PremiseGap",
    "Preservation", "Contrast", "ContrastStep", "InquiryGap", "Investigation", "Challenge",
    "Exclusion", "Withdrawal", "ReviewBatch", "ReviewHistory", "ReviewOffer", "ReviewPlan",
    "ReviewPolicy", "ReviewRun", "ConditionReviewLink", "InteractionReport", "Recut", "RiskTable",
    "RelationAxis", "OrderCheck", "AgentTask", "ToolSpec", "ActionProposal", "ActionResult",
    "AgentEvent", "AgentState", "AxisSpec", "AxisFeedback", "AxisQuality", "AxisQualityPolicy",
    "AxisQualityStore", "EvidenceRecord", "DerivedClaim", "RuleSpec", "ReadOnlyToolRegistry",
    "AgentRuntime", "DynamicModuleSpec", "DynamicModuleManager", "DynamicModuleInfo",
    "DynamicModuleSnapshot", "ModuleEvent", "EvidenceIndex", "DynamicAxisCatalog",
    "DynamicRuleCatalog", "JsonStateStore", "ProjectionRecord", "ConditionOutcome",
    "ConditionGroup", "ConditionTree", "ConditionReduction", "ConditionExecution",
    "ConditionSession", "ConditionCandidate", "ConditionPlan", "condition_candidate",
    "calibrate_candidate", "plan_conditions", "reduce_conditions", "APPROVED_TEMPLATES",
    "OperationCandidate", "OperationCandidateReview", "review_candidate", "TRIGGER_TEMPLATES",
    "OperationTrigger", "TriggeredCandidate", "triggers_from_findings", "triggers_from_reduction",
    "generate_candidates", "grade_candidate", "benefit_eligible", "ActivationRecord",
    "OperationActivationManager", "coordinate_projections", "ReprojectionSession",
    "OperationBinding", "OperationCatalog", "ProjectionTable", "ProjectionSupport",
    "ProjectionNode", "ProjectionNetwork", "NetworkReview", "NetworkExecution", "NetworkSession",
    "PARTITION_ROLES", "ExperimentSplit", "StrategyResult", "StrategyScore", "ExperimentMatrix",
    "PluginManifest", "ProjectionRequest", "ProjectionResponse", "ProjectionPlugin",
    "RouteReview", "synthesize", "DimensionHypothesis", "DimensionRequest", "Finding",
    "Reflection", "Trial", "Evolution", "Block", "Reduction", "Structure", "Comparison",
    "FrontierPoint", "EvidenceQuestion", "FollowUp", "Focus", "InquirySession", "Distillation",
    "Omission", "AgnesClient", "AgnesError",
]

_expose_previous_imports(__name__)
