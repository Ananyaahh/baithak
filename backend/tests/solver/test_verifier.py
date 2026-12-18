"""The independent verifier must catch every kind of invalid assignment."""

import pytest

from app.core.exceptions import SolverInternalError
from app.solver import (
    SolutionVerificationError,
    SolverAssignment,
    SolverGuest,
    SolverHousehold,
    SolverInput,
    SolverPin,
    SolverRelationship,
    SolverTable,
    verify_assignments,
)
from app.solver.verifier import ensure_valid

PROBLEM = SolverInput(
    guests=(
        SolverGuest("a"),
        SolverGuest("b"),
        SolverGuest("c"),
        SolverGuest("d", requires_accessible_seating=True),
    ),
    tables=(
        SolverTable("t1", 4),
        SolverTable("t2", 2, is_accessible=True),
        SolverTable("off", 5, is_active=False, is_accessible=True),
    ),
    households=(SolverHousehold("h", ("a", "b")),),
    keep_apart=(SolverRelationship("k", ("a", "d")),),
    pins=(SolverPin("p", "c", "t1"),),
    excluded_guest_ids=frozenset({"x"}),
)
VALID = {"a": "t1", "b": "t1", "c": "t1", "d": "t2"}


def pairs(mapping: dict[str, str], *extra: tuple[str, str]) -> list[SolverAssignment]:
    return [SolverAssignment(g, t) for g, t in [*mapping.items(), *extra]]


def rules(assignments: list[SolverAssignment]) -> list[str]:
    return [v.rule for v in verify_assignments(PROBLEM, assignments)]


def test_valid_assignment_passes() -> None:
    assert verify_assignments(PROBLEM, pairs(VALID)) == ()
    ensure_valid(PROBLEM, pairs(VALID))


@pytest.mark.parametrize(
    ("assignments", "expected"),
    [
        (pairs({"a": "t1", "b": "t1", "c": "t1"}), ["UNSEATED_GUEST"]),
        (pairs(VALID, ("a", "t1")), ["GUEST_SEATED_MORE_THAN_ONCE"]),
        (pairs(VALID, ("x", "t2")), ["EXCLUDED_GUEST_SEATED"]),
        (pairs(VALID, ("stranger", "t2")), ["UNKNOWN_GUEST"]),
        (pairs({**VALID, "a": "t9", "b": "t9"}), ["UNKNOWN_TABLE"]),
        (pairs({**VALID, "a": "off", "b": "off"}), ["INACTIVE_TABLE"]),
        (pairs({**VALID, "a": "t2", "b": "t2"}), ["CAPACITY_EXCEEDED", "KEEP_APART"]),
        (pairs({**VALID, "b": "t2"}), ["HOUSEHOLD_SPLIT"]),
        (pairs({**VALID, "d": "t1"}), ["KEEP_APART", "ACCESSIBILITY"]),
        (pairs({**VALID, "c": "t2"}), ["PIN"]),
    ],
)
def test_each_violation_is_detected(
    assignments: list[SolverAssignment], expected: list[str]
) -> None:
    assert rules(assignments) == expected


def test_keep_apart_violation() -> None:
    problem = SolverInput(
        guests=(SolverGuest("c"), SolverGuest("d")),
        tables=(SolverTable("t", 2),),
        keep_apart=(SolverRelationship("k", ("c", "d")),),
    )

    [violation] = verify_assignments(problem, pairs({"c": "t", "d": "t"}))

    assert (violation.rule, violation.constraint_id, violation.table_ids) == (
        "KEEP_APART",
        "k",
        ("t",),
    )


def test_ensure_valid_raises_a_solver_internal_error_with_details() -> None:
    with pytest.raises(SolutionVerificationError) as excinfo:
        ensure_valid(PROBLEM, pairs({**VALID, "b": "t2"}))

    assert isinstance(excinfo.value, SolverInternalError)
    assert excinfo.value.details["violations"] == [
        {
            "rule": "HOUSEHOLD_SPLIT",
            "guest_ids": ["a", "b"],
            "table_ids": ["t1", "t2"],
        }
    ]
