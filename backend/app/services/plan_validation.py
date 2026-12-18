"""Service entry point of the plan validator (domain BR-HC, BR-VAL; design §10.3).

Used for every solver-generated plan before it is stored and for every manual
edit (D16). The rules themselves live in one place, the pure verifier
``app.solver.verifier`` (BR-VAL-1): this module only translates the input
snapshot and the lock reference into solver input and delegates.

``assignments`` and ``lock_reference`` map guest IDs to table IDs as strings.
``lock_reference`` is the baseline (replanning) or base plan (manual edit);
without one, table locks have no effect (D28).
"""

from collections.abc import Mapping
from typing import Any

from app.services.solver_adapter import solver_input_from_snapshot
from app.solver.domain import SolverAssignment
from app.solver.verifier import (
    ACCESSIBILITY,
    CAPACITY_EXCEEDED,
    EXCLUDED_GUEST_SEATED,
    HOUSEHOLD_SPLIT,
    INACTIVE_TABLE,
    KEEP_APART,
    LOCK,
    PIN,
    UNKNOWN_GUEST,
    UNKNOWN_TABLE,
    UNSEATED_GUEST,
    Violation,
    verify_assignments,
)

__all__ = [
    "ACCESSIBILITY",
    "CAPACITY_EXCEEDED",
    "EXCLUDED_GUEST_SEATED",
    "HOUSEHOLD_SPLIT",
    "INACTIVE_TABLE",
    "KEEP_APART",
    "LOCK",
    "PIN",
    "UNKNOWN_GUEST",
    "UNKNOWN_TABLE",
    "UNSEATED_GUEST",
    "Violation",
    "validate_plan",
]


def validate_plan(
    snapshot: Mapping[str, Any],
    assignments: Mapping[str, str],
    lock_reference: Mapping[str, str] | None = None,
) -> list[Violation]:
    """Return every hard-constraint violation, in a deterministic order."""
    problem = solver_input_from_snapshot(snapshot, lock_reference=lock_reference)
    pairs = [SolverAssignment(guest_id, table_id) for guest_id, table_id in assignments.items()]
    return list(verify_assignments(problem, pairs))
