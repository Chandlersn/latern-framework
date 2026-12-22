"""有限投影空间上的自适应选问器。"""

from .core import Axis, Case, Decision, Space
from .discovery import Model, Projection, Record, discover, distinguish
from .theory import Field, Schema, hypotheses
from .selection import balance
from .refinement import refine
from .field_plan import FieldPlan
from .reprojection import Question, Reprojection, Summary
from .future import ThresholdBook, ThresholdSpace
from .separation import QuestionBank
from .architecture import architecture_manifest, layers_for
from .framework import (SearchResult, stop_reason, PartitionIdentity, partition_independence,
                        APPROVED_TEMPLATES, OperationCandidate, OperationCandidateReview, review_candidate,
                        OperationTrigger, TriggeredCandidate, generate_candidates, grade_candidate,
                        benefit_eligible, ActivationRecord, OperationActivationManager, coordinate_projections,
                        ReprojectionSession, OperationBinding, OperationCatalog,
                        ExperimentSplit, StrategyResult, StrategyScore, ExperimentMatrix)
from .framework import (Challenge, Contrast, Lantern, Task, Rule, Limits, Operator, Premise, PremiseRequirement,
                        Principle, ReviewPolicy, ConditionCandidate, ConditionGroup, ConditionOutcome,
                        ConditionPlan, ConditionReduction, ConditionTree, ConditionExecution, ConditionSession,
                         condition_candidate, calibrate_candidate,
                        ConditionReviewLink, plan_conditions, reduce_conditions, compose, synthesize,
                        ActionProposal, ActionResult, AgentEvent, AgentRuntime, AgentState,
                        AgentTask, AxisFeedback, AxisQuality, AxisQualityPolicy, AxisQualityStore, AxisSpec, DynamicAxisCatalog, DynamicModuleInfo, DynamicModuleManager, DynamicModuleSnapshot,
                        DerivedClaim, DynamicModuleSpec, DynamicRuleCatalog, EvidenceIndex, EvidenceRecord, ModuleEvent, ProjectionRecord,
                        RuleSpec,
                        ReadOnlyToolRegistry, ToolSpec, PluginManifest, ProjectionRequest,
                        ProjectionResponse, ProjectionPlugin)
from .framework import JsonStateStore

__all__ = ["SearchResult", "stop_reason", "PartitionIdentity", "partition_independence", "APPROVED_TEMPLATES", "OperationCandidate", "OperationCandidateReview", "review_candidate", "OperationTrigger", "TriggeredCandidate", "generate_candidates", "grade_candidate", "benefit_eligible", "ActivationRecord", "OperationActivationManager", "ExperimentSplit", "StrategyResult", "StrategyScore", "ExperimentMatrix", "Axis", "Case", "Decision", "Space", "Model", "Projection", "Record",
           "balance", "discover", "distinguish", "refine", "Field", "FieldPlan", "Schema", "hypotheses",
           "Question", "Reprojection", "Summary", "QuestionBank", "ThresholdBook", "ThresholdSpace",
           "Challenge", "Contrast", "Lantern", "Task", "Rule", "Limits", "Operator", "Premise", "PremiseRequirement",
           "Principle", "ReviewPolicy", "ConditionReviewLink", "ConditionOutcome", "ConditionGroup", "ConditionTree",
           "ConditionReduction", "ConditionCandidate", "ConditionPlan", "ConditionExecution", "ConditionSession",
            "condition_candidate", "calibrate_candidate",
           "plan_conditions", "reduce_conditions", "compose", "synthesize", "AgentTask",
           "ToolSpec", "ActionProposal", "ActionResult", "AgentEvent", "AgentState", "AxisSpec", "AxisFeedback", "AxisQuality", "AxisQualityPolicy", "AxisQualityStore",
           "EvidenceRecord", "DerivedClaim", "RuleSpec", "EvidenceIndex", "coordinate_projections",
           "ReprojectionSession", "OperationBinding", "OperationCatalog",
           "ReadOnlyToolRegistry", "AgentRuntime", "DynamicModuleSpec", "DynamicModuleManager",
           "DynamicModuleInfo", "DynamicModuleSnapshot", "ModuleEvent", "DynamicAxisCatalog",
           "DynamicRuleCatalog", "JsonStateStore", "ProjectionRecord", "PluginManifest",
           "ProjectionRequest", "ProjectionResponse", "ProjectionPlugin",
           "architecture_manifest", "layers_for"]
