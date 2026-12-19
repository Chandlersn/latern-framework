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
from .framework import Lantern, Task, Rule, Limits, Operator, Principle, compose, synthesize

__all__ = ["Axis", "Case", "Decision", "Space", "Model", "Projection", "Record",
           "balance", "discover", "distinguish", "refine", "Field", "FieldPlan", "Schema", "hypotheses",
           "Question", "Reprojection", "Summary", "QuestionBank", "ThresholdBook", "ThresholdSpace",
           "Lantern", "Task", "Rule", "Limits", "Operator", "Principle", "compose", "synthesize"]
