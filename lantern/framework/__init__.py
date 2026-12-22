"""One task, one subject revision and a reusable set of grounded operations."""

from ..core import Axis
from ..theory import Field, Principle, Schema
from .adapters import ModelProposer, TextReader
from .agnes import AgnesClient, AgnesError
from .bindings import Operator, compose, schema_rules, synthesize
from .contracts import SearchResult, stop_reason, PartitionIdentity, partition_independence
from .contracts import (Comparison, Cycle, DimensionHypothesis, DimensionRequest, EvidenceQuestion,
                        Finding, Focus, FollowUp, FrontierPoint, Gap, GoalAudit, Limits, Memory, Observation,
                        Plan, Premise, PremiseFinding, PremisePath, PremiseReport, PremiseRequirement, Proposal,
                        Reflection, Result, Review, Route, RouteReview, Rule,
                        Selection, Step, Task, Trial)
from .engine import Lantern
from .challenge import Challenge, Exclusion, Withdrawal
from .contrast import Contrast, ContrastStep, InquiryGap, Investigation
from .distillation import Distillation, Omission
from .evolution import Evolution
from .preservation import PremiseGap, Preservation
from .reduction import Block, Reduction, Structure
from .session import InquirySession
from .budget import (ConditionReviewLink, ReviewBatch, ReviewHistory, ReviewOffer,
                     ReviewPlan, ReviewPolicy, ReviewRun)
from .interaction import InteractionReport, Recut, RiskTable
from .relations import OrderCheck, RelationAxis
from .agent_contracts import (ActionProposal, ActionResult, AgentEvent, AgentState, AgentTask,
                              DynamicModuleInfo, DynamicModuleSnapshot, DynamicModuleSpec,
                              AxisSpec, DerivedClaim, EvidenceRecord, ModuleEvent, ProjectionRecord,
                              RuleSpec, ToolSpec)
from .dynamic_modules import DynamicAxisCatalog, DynamicModuleManager, DynamicRuleCatalog
from .evidence_index import EvidenceIndex
from .axis_quality import AxisFeedback, AxisQuality, AxisQualityPolicy, AxisQualityStore
from .runtime import AgentRuntime
from .state_store import JsonStateStore
from .tool_runtime import ReadOnlyToolRegistry
from .plugin import PluginManifest, ProjectionPlugin, ProjectionRequest, ProjectionResponse
from .conditions import (ConditionCandidate, ConditionExecution, ConditionGroup,
                         ConditionOutcome, ConditionPlan, ConditionReduction, ConditionSession, ConditionTree,
                         condition_candidate, calibrate_candidate, plan_conditions, reduce_conditions)
from .operation_candidates import (APPROVED_TEMPLATES, OperationCandidate,
                                   OperationCandidateReview, review_candidate)
from .operation_triggers import (TRIGGER_TEMPLATES, OperationTrigger, TriggeredCandidate,
                                 triggers_from_findings, triggers_from_reduction,
                                 generate_candidates, grade_candidate, benefit_eligible)
from .operation_catalog import OperationBinding, OperationCatalog
from .operation_activation import ActivationRecord, OperationActivationManager
from .coordination import coordinate_projections
from .cooperative_projection import ReprojectionSession
from .experiment_matrix import (PARTITION_ROLES, ExperimentSplit, StrategyResult,
                                StrategyScore, ExperimentMatrix)

__all__ = ["SearchResult", "stop_reason", "PartitionIdentity", "partition_independence", "Axis", "Field", "Principle", "Schema", "Lantern", "Task", "Rule",
           "Limits", "Operator", "compose", "schema_rules", "Observation",
           "Proposal", "Review", "Cycle", "Result", "Memory", "Selection",
           "Plan", "Step", "TextReader", "ModelProposer", "Gap", "GoalAudit", "Route",
           "Premise", "PremiseFinding", "PremisePath", "PremiseReport",
           "PremiseRequirement", "PremiseGap", "Preservation",
           "Contrast", "ContrastStep", "InquiryGap", "Investigation",
           "Challenge", "Exclusion", "Withdrawal",
           "ReviewBatch", "ReviewHistory", "ReviewOffer", "ReviewPlan", "ReviewPolicy", "ReviewRun",
           "ConditionReviewLink",
           "InteractionReport", "Recut", "RiskTable",
           "RelationAxis", "OrderCheck",
           "AgentTask", "ToolSpec", "ActionProposal", "ActionResult", "AgentEvent",
           "AgentState", "AxisSpec", "AxisFeedback", "AxisQuality", "AxisQualityPolicy", "AxisQualityStore", "EvidenceRecord", "DerivedClaim", "RuleSpec", "ReadOnlyToolRegistry", "AgentRuntime", "DynamicModuleSpec",
           "DynamicModuleManager", "DynamicModuleInfo", "DynamicModuleSnapshot", "ModuleEvent",
           "EvidenceIndex",
           "DynamicAxisCatalog", "DynamicRuleCatalog", "JsonStateStore", "ProjectionRecord",
           "ConditionOutcome", "ConditionGroup", "ConditionTree", "ConditionReduction", "ConditionExecution", "ConditionSession",
           "ConditionCandidate", "ConditionPlan", "condition_candidate", "calibrate_candidate", "plan_conditions",
           "reduce_conditions",
           "APPROVED_TEMPLATES", "OperationCandidate", "OperationCandidateReview", "review_candidate",
           "TRIGGER_TEMPLATES", "OperationTrigger", "TriggeredCandidate", "triggers_from_findings",
           "triggers_from_reduction", "generate_candidates", "grade_candidate", "benefit_eligible",
           "ActivationRecord", "OperationActivationManager", "coordinate_projections", "ReprojectionSession",
           "OperationBinding", "OperationCatalog",
           "PARTITION_ROLES", "ExperimentSplit", "StrategyResult", "StrategyScore", "ExperimentMatrix",
           "PluginManifest", "ProjectionRequest", "ProjectionResponse", "ProjectionPlugin",
           "RouteReview", "synthesize", "DimensionHypothesis", "DimensionRequest",
           "Finding", "Reflection", "Trial", "Evolution", "Block", "Reduction", "Structure",
           "Comparison", "FrontierPoint", "EvidenceQuestion", "FollowUp", "Focus", "InquirySession",
           "Distillation", "Omission", "AgnesClient", "AgnesError"]
