"""Enumerated values stored by the domain models.

Values are the uppercase strings of docs/domain-specification.md.
"""

from enum import StrEnum


class AttendanceStatus(StrEnum):
    INVITED = "INVITED"
    CONFIRMED = "CONFIRMED"
    DECLINED = "DECLINED"
    CANCELLED = "CANCELLED"


class GroupingRule(StrEnum):
    REQUIRED = "REQUIRED"
    NONE = "NONE"


class PreferenceType(StrEnum):
    PREFERRED_ZONE = "PREFERRED_ZONE"
    COMPANION = "COMPANION"
    WARMTH_SENSITIVITY = "WARMTH_SENSITIVITY"


class ConstraintType(StrEnum):
    KEEP_APART = "KEEP_APART"
    PIN_TO_TABLE = "PIN_TO_TABLE"
    LOCK_TABLE = "LOCK_TABLE"


class RunMode(StrEnum):
    INITIAL = "INITIAL"
    REPLAN = "REPLAN"


class StabilityMode(StrEnum):
    SOFT = "SOFT"
    FREEZE_UNAFFECTED = "FREEZE_UNAFFECTED"
    MAX_MOVES = "MAX_MOVES"


class RunStatus(StrEnum):
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class SolverStatus(StrEnum):
    OPTIMAL = "OPTIMAL"
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    UNKNOWN = "UNKNOWN"


class FailureCode(StrEnum):
    MODEL_INVALID = "MODEL_INVALID"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    ABANDONED = "ABANDONED"
    EVENT_ARCHIVED = "EVENT_ARCHIVED"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class PlanSource(StrEnum):
    SOLVER = "SOLVER"
    MANUAL = "MANUAL"


class AchievementScope(StrEnum):
    PERSONAL = "PERSONAL"
    EVENT_CHALLENGE = "EVENT_CHALLENGE"
