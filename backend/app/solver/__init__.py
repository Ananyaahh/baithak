"""Seating optimization engine (OR-Tools CP-SAT).

Pure and independent of the application: this package must never import
SQLAlchemy, FastAPI, ``app.models``, ``app.db``, ``app.api`` or
``app.services``. Dependencies point one way: services -> solver.
"""

from app.solver.domain import (
    PrecheckFinding,
    SolverAssignment,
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
)
from app.solver.engine import solve
from app.solver.precheck import precheck
from app.solver.verifier import SolutionVerificationError, Violation, verify_assignments

__all__ = [
    "PrecheckFinding",
    "SolutionVerificationError",
    "SolverAssignment",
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
    "Violation",
    "precheck",
    "solve",
    "verify_assignments",
]
