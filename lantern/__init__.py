"""Public entry points for the Lantern projection framework."""

from pathlib import Path as _Path

from ._compat import expose_previous_imports as _expose_previous_imports
from .core import Axis, Case, Decision, Space
from .discovery import Model, Projection, Record, discover, distinguish
from .theory import Field, Schema, hypotheses
from .discrete.selection import balance
from .discrete.refinement import refine
from .discrete.field_plan import FieldPlan
from .discrete.reprojection import Question, Reprojection, Summary
from .discrete.future import ThresholdBook, ThresholdSpace
from .discrete.separation import QuestionBank
from .architecture import architecture_manifest, layers_for

from .framework import (
    # Core objects and contracts
    SearchResult, stop_reason, PartitionIdentity, partition_independence, Lantern, Task, Rule,
    Limits, Operator, Premise, PremiseRequirement, Principle, compose, synthesize,
    # Reasoning and review
    Challenge, Contrast,
    # Conditions and evaluation
    ExperimentSplit, StrategyResult, StrategyScore, ExperimentMatrix, ReviewPolicy,
    ConditionCandidate, ConditionGroup, ConditionOutcome, ConditionPlan, ConditionReduction,
    ConditionTree, ConditionExecution, ConditionSession, condition_candidate, calibrate_candidate,
    ConditionReviewLink, plan_conditions, reduce_conditions,
    # Operation lifecycle
    APPROVED_TEMPLATES, OperationCandidate, OperationCandidateReview, review_candidate,
    OperationTrigger, TriggeredCandidate, generate_candidates, grade_candidate, benefit_eligible,
    ActivationRecord, OperationActivationManager, OperationBinding, OperationCatalog,
    # Projection and replay
    ProjectionTable, ProjectionSupport, ProjectionNode, ProjectionNetwork, NetworkReview,
    NetworkExecution, NetworkSession,
    # Agent runtime and evidence
    coordinate_projections, ReprojectionSession, ActionProposal, ActionResult, AgentEvent,
    AgentRuntime, AgentState, AgentTask, AxisFeedback, AxisQuality, AxisQualityPolicy,
    AxisQualityStore, AxisSpec, DynamicAxisCatalog, DynamicModuleInfo, DynamicModuleManager,
    DynamicModuleSnapshot, DerivedClaim, DynamicModuleSpec, DynamicRuleCatalog, EvidenceIndex,
    EvidenceRecord, ModuleEvent, ProjectionRecord, RuleSpec, ReadOnlyToolRegistry, ToolSpec,
    JsonStateStore,
    # Host plugin
    PluginManifest, ProjectionRequest, ProjectionResponse, ProjectionPlugin,
)

__all__ = [
    "SearchResult", "stop_reason", "PartitionIdentity", "partition_independence",
    "APPROVED_TEMPLATES", "OperationCandidate", "OperationCandidateReview", "review_candidate",
    "OperationTrigger", "TriggeredCandidate", "generate_candidates", "grade_candidate",
    "benefit_eligible", "ActivationRecord", "OperationActivationManager", "ExperimentSplit",
    "StrategyResult", "StrategyScore", "ExperimentMatrix", "Axis", "Case", "Decision", "Space",
    "Model", "Projection", "Record", "balance", "discover", "distinguish", "refine", "Field",
    "FieldPlan", "Schema", "hypotheses", "Question", "Reprojection", "Summary", "QuestionBank",
    "ThresholdBook", "ThresholdSpace", "Challenge", "Contrast", "Lantern", "Task", "Rule",
    "Limits", "Operator", "Premise", "PremiseRequirement", "Principle", "ReviewPolicy",
    "ConditionReviewLink", "ConditionOutcome", "ConditionGroup", "ConditionTree",
    "ConditionReduction", "ConditionCandidate", "ConditionPlan", "ConditionExecution",
    "ConditionSession", "condition_candidate", "calibrate_candidate", "plan_conditions",
    "reduce_conditions", "compose", "synthesize", "AgentTask", "ToolSpec", "ActionProposal",
    "ActionResult", "AgentEvent", "AgentState", "AxisSpec", "AxisFeedback", "AxisQuality",
    "AxisQualityPolicy", "AxisQualityStore", "EvidenceRecord", "DerivedClaim", "RuleSpec",
    "EvidenceIndex", "coordinate_projections", "ReprojectionSession", "OperationBinding",
    "OperationCatalog", "ProjectionTable", "ProjectionSupport", "ProjectionNode",
    "ProjectionNetwork", "NetworkReview", "NetworkExecution", "NetworkSession",
    "ReadOnlyToolRegistry", "AgentRuntime", "DynamicModuleSpec", "DynamicModuleManager",
    "DynamicModuleInfo", "DynamicModuleSnapshot", "ModuleEvent", "DynamicAxisCatalog",
    "DynamicRuleCatalog", "JsonStateStore", "ProjectionRecord", "PluginManifest",
    "ProjectionRequest", "ProjectionResponse", "ProjectionPlugin", "architecture_manifest",
    "layers_for",
]

_expose_previous_imports(__name__)

# The original "python -m lantern.<driver>" commands remain runnable. Keep
# drivers out of the import graph until invoked, and never touch sys.path.
_package = _Path(__file__).parent
__path__.extend(str(_package / part) for part in ("studies", "studies/publishing", "examples"))
