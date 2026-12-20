"""Seating optimization engine (OR-Tools CP-SAT).

Pure and independent of the application: this package must never import
SQLAlchemy, FastAPI, ``app.models``, ``app.db``, ``app.api`` or
``app.services``. Dependencies point one way: services -> solver.
"""

from app.solver.domain import (
    ObjectiveBreakdown,
    ObjectiveDirection,
    ObjectiveTerm,
    ObjectiveTermKey,
    ObjectiveWeights,
    PrecheckFinding,
    SolverAssignment,
    SolverCompanionPreference,
    SolverGuest,
    SolverHousehold,
    SolverInput,
    SolverInputError,
    SolverMetrics,
    SolverParameters,
    SolverPin,
    SolverRelationship,
    SolverResult,
    SolverStatus,
    SolverTable,
    SolverTableLock,
    SolverZonePreference,
)
from app.solver.engine import SOLVER_VERSION, solve
from app.solver.objective import evaluate_objective
from app.solver.precheck import precheck
from app.solver.verifier import SolutionVerificationError, Violation, verify_assignments

__all__ = [
    "SOLVER_VERSION",
    "ObjectiveBreakdown",
    "ObjectiveDirection",
    "ObjectiveTerm",
    "ObjectiveTermKey",
    "ObjectiveWeights",
    "PrecheckFinding",
    "SolutionVerificationError",
    "SolverAssignment",
    "SolverCompanionPreference",
    "SolverGuest",
    "SolverHousehold",
    "SolverInput",
    "SolverInputError",
    "SolverMetrics",
    "SolverParameters",
    "SolverPin",
    "SolverRelationship",
    "SolverResult",
    "SolverStatus",
    "SolverTable",
    "SolverTableLock",
    "SolverZonePreference",
    "Violation",
    "evaluate_objective",
    "precheck",
    "solve",
    "verify_assignments",
]
