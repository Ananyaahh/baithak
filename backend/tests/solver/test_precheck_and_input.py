"""Pre-checks (proofs of infeasibility only) and solver input validation."""

import math
from typing import Any

import pytest

from app.core.exceptions import SolverInternalError
from app.solver import (
    PrecheckFinding,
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
    precheck,
)
from app.solver.domain import SolverAssignment


def guests(*ids: str, accessible: str = "") -> tuple[SolverGuest, ...]:
    return tuple(SolverGuest(g, requires_accessible_seating=g in accessible) for g in ids)


def codes(problem: SolverInput) -> list[str]:
    return [f.code for f in precheck(problem)]


# --- precheck: definite infeasibility ----------------------------------------


def test_insufficient_total_capacity_counts_active_tables_only() -> None:
    problem = SolverInput(
        guests=guests(*"abc"),
        tables=(SolverTable("t1", 2), SolverTable("off", 9, is_active=False)),
    )

    [finding] = precheck(problem)

    assert finding == PrecheckFinding("INSUFFICIENT_CAPACITY", table_ids=("t1",))
    assert finding.as_dict() == {
        "code": "INSUFFICIENT_CAPACITY",
        "guest_ids": [],
        "table_ids": ["t1"],
        "constraint_ids": [],
    }


def test_insufficient_accessible_capacity() -> None:
    problem = SolverInput(
        guests=guests(*"abc", accessible="ab"),
        tables=(SolverTable("t1", 1, is_accessible=True), SolverTable("t2", 5)),
    )

    assert codes(problem) == ["INSUFFICIENT_ACCESSIBLE_CAPACITY"]


def test_household_larger_than_any_eligible_table() -> None:
    problem = SolverInput(
        guests=guests(*"abcd", accessible="a"),
        tables=(SolverTable("t1", 2, is_accessible=True), SolverTable("t2", 6)),
        households=(SolverHousehold("h", ("a", "b", "c")),),
    )

    [finding] = precheck(problem)

    assert finding.code == "HOUSEHOLD_TOO_LARGE" and finding.constraint_ids == ("h",)


def test_households_sharing_a_member_form_one_group() -> None:
    problem = SolverInput(
        guests=guests(*"abc"),
        tables=(SolverTable("t1", 2), SolverTable("t2", 2)),
        households=(SolverHousehold("h1", ("a", "b")), SolverHousehold("h2", ("b", "c"))),
    )

    [finding] = precheck(problem)

    assert finding.code == "HOUSEHOLD_TOO_LARGE"
    assert set(finding.guest_ids) == {"a", "b", "c"} and set(finding.constraint_ids) == {"h1", "h2"}


def test_keep_apart_inside_a_required_household() -> None:
    problem = SolverInput(
        guests=guests(*"ab"),
        tables=(SolverTable("t", 4),),
        households=(SolverHousehold("h", ("a", "b")),),
        keep_apart=(SolverRelationship("k", ("a", "b")),),
    )

    [finding] = precheck(problem)

    assert finding.code == "KEEP_APART_WITHIN_HOUSEHOLD" and finding.constraint_ids == ("k", "h")


def test_household_members_pinned_to_different_tables_conflict() -> None:
    problem = SolverInput(
        guests=guests(*"ab"),
        tables=(SolverTable("t1", 2), SolverTable("t2", 2)),
        households=(SolverHousehold("h", ("a", "b")),),
        pins=(SolverPin("p1", "a", "t1"), SolverPin("p2", "b", "t2")),
    )

    [finding] = precheck(problem)

    assert finding.code == "CONFLICTING_PINS" and finding.table_ids == ("t1", "t2")


def test_one_guest_pinned_to_two_tables_conflicts() -> None:
    problem = SolverInput(
        guests=guests("a"),
        tables=(SolverTable("t1", 2), SolverTable("t2", 2)),
        pins=(SolverPin("p1", "a", "t1"), SolverPin("p2", "a", "t2")),
    )

    assert codes(problem) == ["CONFLICTING_PINS"]


def test_keep_apart_pair_pinned_to_the_same_table() -> None:
    problem = SolverInput(
        guests=guests(*"abc"),
        tables=(SolverTable("t1", 4), SolverTable("t2", 4)),
        households=(SolverHousehold("h", ("b", "c")),),
        keep_apart=(SolverRelationship("k", ("a", "c")),),
        # c is not pinned itself, but its household member b is.
        pins=(SolverPin("p1", "a", "t1"), SolverPin("p2", "b", "t1")),
    )

    [finding] = precheck(problem)

    assert finding == PrecheckFinding(
        "KEEP_APART_PINNED_TOGETHER",
        guest_ids=("a", "c"),
        table_ids=("t1",),
        constraint_ids=("k", "p1", "p2"),
    )


def test_keep_apart_pair_pinned_to_different_tables_is_fine() -> None:
    problem = SolverInput(
        guests=guests(*"ab"),
        tables=(SolverTable("t1", 4), SolverTable("t2", 4)),
        keep_apart=(SolverRelationship("k", ("a", "b")),),
        pins=(SolverPin("p1", "a", "t1"), SolverPin("p2", "b", "t2")),
    )

    assert precheck(problem) == ()


def test_pins_to_unusable_tables() -> None:
    problem = SolverInput(
        guests=guests(*"abc", accessible="b"),
        tables=(
            SolverTable("off", 4, is_active=False),
            SolverTable("plain", 4),
            SolverTable("ramp", 4, is_accessible=True),
        ),
        pins=(SolverPin("p1", "a", "off"), SolverPin("p2", "b", "plain")),
    )

    assert codes(problem) == ["PIN_TO_INACTIVE_TABLE", "PIN_TO_INACCESSIBLE_TABLE"]


def test_pinned_guests_and_their_households_exceed_capacity() -> None:
    problem = SolverInput(
        guests=guests(*"abcd"),
        tables=(SolverTable("t1", 2), SolverTable("t2", 4)),
        households=(SolverHousehold("h", ("a", "b")),),
        pins=(SolverPin("p1", "a", "t1"), SolverPin("p2", "c", "t1")),
    )

    [finding] = precheck(problem)

    assert finding.code == "PINNED_OVER_CAPACITY"
    assert set(finding.guest_ids) == {"a", "b", "c"} and set(finding.constraint_ids) == {"p1", "p2"}


@pytest.mark.parametrize(
    "problem",
    [
        # Exactly enough capacity, household exactly fills the largest table,
        # pins exactly fill their table: tight, but feasible.
        SolverInput(
            guests=guests(*"abcd"),
            tables=(SolverTable("t1", 3), SolverTable("t2", 1)),
            households=(SolverHousehold("h", ("a", "b", "c")),),
            pins=(SolverPin("p", "a", "t1"),),
        ),
        # Bin-packing infeasibility is not provable cheaply: left to CP-SAT.
        SolverInput(
            guests=guests(*"abcd"),
            tables=(SolverTable("t1", 3), SolverTable("t2", 1)),
            households=(SolverHousehold("h1", ("a", "b")), SolverHousehold("h2", ("c", "d"))),
        ),
        SolverInput(guests=(), tables=()),
    ],
)
def test_suspicious_but_unproven_configurations_are_not_reported(problem: SolverInput) -> None:
    assert precheck(problem) == ()


# --- input validation ---------------------------------------------------------------


def valid_input(**overrides: Any) -> SolverInput:
    values: dict[str, Any] = {
        "guests": guests("a", "b"),
        "tables": (SolverTable("t", 2),),
    }
    values.update(overrides)
    return SolverInput(**values)


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({"guests": [SolverGuest("a")]}, "guests must be a tuple"),
        ({"excluded_guest_ids": {"x"}}, "excluded_guest_ids must be a frozenset"),
        ({"guests": guests("a", "a")}, "duplicate guest ids"),
        ({"guests": (SolverGuest(""),)}, "guest id must be a non-empty string"),
        ({"guests": (SolverGuest("a", requires_accessible_seating=1),)}, "must be a bool"),  # type: ignore[arg-type]
        ({"tables": (SolverTable("t", 0),)}, "capacity must be an integer >= 1"),
        ({"tables": (SolverTable("t", True),)}, "capacity must be an integer >= 1"),
        ({"tables": (SolverTable("t", 2), SolverTable("t", 3))}, "duplicate table ids"),
        ({"tables": (SolverTable("t", 2, is_active=None),)}, "must be bools"),  # type: ignore[arg-type]
        ({"excluded_guest_ids": frozenset({"a"})}, "both included and excluded"),
        ({"households": (SolverHousehold("h", ()),)}, "non-empty tuple of members"),
        ({"households": (SolverHousehold("h", ("a", "a")),)}, "lists a member twice"),
        ({"households": (SolverHousehold("h", ("a", "zz")),)}, "unknown guest 'zz'"),
        (
            {
                "households": (SolverHousehold("h", ("a", "x")),),
                "excluded_guest_ids": frozenset({"x"}),
            },
            "excluded guest 'x'",
        ),
        ({"keep_apart": (SolverRelationship("k", ("a", "a")),)}, "same guest twice"),
        ({"keep_apart": (SolverRelationship("k", ("a",)),)}, "exactly two guests"),  # type: ignore[arg-type]
        ({"keep_apart": (SolverRelationship("k", ("a", "zz")),)}, "unknown guest"),
        ({"pins": (SolverPin("p", "zz", "t"),)}, "unknown guest"),
        ({"pins": (SolverPin("p", "a", "t9"),)}, "unknown table 't9'"),
        ({"pins": (SolverPin("p", "a", "t"), SolverPin("p", "b", "t"))}, "duplicate pin ids"),
    ],
)
def test_malformed_input_is_rejected(overrides: dict[str, Any], fragment: str) -> None:
    with pytest.raises(SolverInputError) as excinfo:
        valid_input(**overrides)

    assert isinstance(excinfo.value, SolverInternalError)
    assert any(fragment in problem for problem in excinfo.value.problems), excinfo.value.problems


@pytest.mark.parametrize(
    "kwargs",
    [
        {"time_limit_seconds": 0},
        {"time_limit_seconds": -1.0},
        {"time_limit_seconds": math.nan},
        {"time_limit_seconds": math.inf},
        {"time_limit_seconds": True},
        {"time_limit_seconds": 1.0, "num_workers": 0},
        {"time_limit_seconds": 1.0, "num_workers": 1.5},
        {"time_limit_seconds": 1.0, "random_seed": -1},
        {"time_limit_seconds": 1.0, "random_seed": 2**31},
    ],
)
def test_malformed_parameters_are_rejected(kwargs: dict[str, Any]) -> None:
    with pytest.raises(SolverInputError):
        SolverParameters(**kwargs)


def test_result_invariants() -> None:
    stats = SolverMetrics(wall_time_seconds=0.0)
    with pytest.raises(SolverInternalError):
        SolverResult(SolverStatus.UNKNOWN, stats, assignments=(SolverAssignment("a", "t"),))
    with pytest.raises(SolverInternalError):
        SolverResult(SolverStatus.OPTIMAL, stats, precheck_findings=(PrecheckFinding("X"),))


def test_domain_types_are_immutable() -> None:
    guest = SolverGuest("a")
    with pytest.raises(AttributeError):
        guest.id = "b"  # type: ignore[misc]
