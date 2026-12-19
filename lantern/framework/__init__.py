"""One task, one subject revision and a reusable set of grounded operations."""

from ..core import Axis
from ..theory import Field, Principle, Schema
from .adapters import ModelProposer, TextReader
from .agnes import AgnesClient, AgnesError
from .bindings import Operator, compose, schema_rules, synthesize
from .contracts import (Comparison, Cycle, DimensionHypothesis, DimensionRequest, EvidenceQuestion,
                        Finding, Focus, FollowUp, FrontierPoint, Gap, GoalAudit, Limits, Memory, Observation,
                        Plan, Proposal, Reflection, Result, Review, Route, RouteReview, Rule,
                        Selection, Step, Task, Trial)
from .engine import Lantern
from .distillation import Distillation, Omission
from .evolution import Evolution
from .reduction import Block, Reduction, Structure
from .session import InquirySession

__all__ = ["Axis", "Field", "Principle", "Schema", "Lantern", "Task", "Rule",
           "Limits", "Operator", "compose", "schema_rules", "Observation",
           "Proposal", "Review", "Cycle", "Result", "Memory", "Selection",
           "Plan", "Step", "TextReader", "ModelProposer", "Gap", "GoalAudit", "Route",
           "RouteReview", "synthesize", "DimensionHypothesis", "DimensionRequest",
           "Finding", "Reflection", "Trial", "Evolution", "Block", "Reduction", "Structure",
           "Comparison", "FrontierPoint", "EvidenceQuestion", "FollowUp", "Focus", "InquirySession",
           "Distillation", "Omission", "AgnesClient", "AgnesError"]
