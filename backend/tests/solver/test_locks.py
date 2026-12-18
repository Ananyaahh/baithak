"""BR-HC-7 table locks (D28) in solver input, CP-SAT model, verifier and prechecks."""

from typing import Any

import pytest

from app.solver import (
    PrecheckFinding,
    SolverAssignment,
    SolverGuest,
    SolverHousehold,
    SolverInput,
    SolverInputError,
    SolverParameters,
    SolverPin,
    SolverRelationship,
    SolverStatus,
    SolverTable,
    SolverTableLock,
    precheck,
    solve,
    verify_assignments,
)

PARAMS = SolverParameters(time_limit_seconds=10.0, num_workers=1, random_seed=3)


def guests(*ids: str, accessible: str = "") -> tuple[SolverGuest, ...]:
    return tuple(SolverGuest(g, requires_accessible_seating=g in accessible) for g in ids)


def lock(table_id: str, *guest_ids: str, lock_id: str = "L") -> SolverTableLock:
    return SolverTableLock(lock_id, table_id, guest_ids)


def codes(problem: SolverInput) -> list[str]:
    return [f.code for f in precheck(problem)]


# --- CP-SAT model ------------------------------------------------------------------------------


def test_locked_table_keeps_exactly_its_guests() -> None:
    problem = SolverInput(
        guests=guests(*"abcde"),
        tables=(SolverTable("t1", 4), SolverTable("t2", 4)),
        locks=(lock("t1", "a", "b"),),
    )

    result = solve(problem, PARAMS)

    seating = result.assignment_map()
    assert result.status is SolverStatus.OPTIMAL
    assert {g for g, t in seating.items() if t == "t1"} == {"a", "b"}
    assert verify_assignments(problem, result.assignments) == ()


def test_seats_freed_by_excluded_guests_stay_empty() -> None:
    # The baseline had a, x and y at t1; x and y are now excluded, so the lock
    # keeps only a. t1 has free seats, but nobody may take them.
    base: dict[str, Any] = {
        "guests": guests(*"abcd"),
        "tables": (SolverTable("t1", 3), SolverTable("t2", 3)),
        "excluded_guest_ids": frozenset({"x", "y"}),
        "locks": (lock("t1", "a"),),
    }

    fits = solve(SolverInput(**base), PARAMS)
    one_more = solve(SolverInput(**{**base, "guests": guests(*"abcde")}), PARAMS)

    assert fits.status is SolverStatus.OPTIMAL
    assert {g for g, t in fits.assignment_map().items() if t == "t1"} == {"a"}
    assert one_more.status is SolverStatus.INFEASIBLE  # proven by CP-SAT, not the precheck
    assert one_more.precheck_findings == ()


def test_empty_locked_table_stays_empty() -> None:
    problem = SolverInput(
        guests=guests(*"ab"),
        tables=(SolverTable("t1", 4), SolverTable("t2", 2)),
        locks=(lock("t1"),),
    )

    assert set(solve(problem, PARAMS).assignment_map().values()) == {"t2"}


def test_without_locks_the_same_problem_is_unconstrained() -> None:
    problem = SolverInput(guests=guests(*"ab"), tables=(SolverTable("t1", 4),))

    assert solve(problem, PARAMS).status is SolverStatus.OPTIMAL


# --- verifier ----------------------------------------------------------------------------------

PROBLEM = SolverInput(
    guests=guests(*"abc"),
    tables=(SolverTable("t1", 3), SolverTable("t2", 3)),
    excluded_guest_ids=frozenset({"x"}),
    locks=(lock("t1", "a", "b"),),
)


def pairs(mapping: dict[str, str]) -> list[SolverAssignment]:
    return [SolverAssignment(g, t) for g, t in mapping.items()]


@pytest.mark.parametrize(
    ("mapping", "expected_guests"),
    [
        ({"a": "t1", "b": "t1", "c": "t2"}, None),
        ({"a": "t1", "b": "t2", "c": "t2"}, ("b",)),  # a locked guest left
        ({"a": "t1", "b": "t1", "c": "t1"}, ("c",)),  # another guest joined
        ({"a": "t2", "b": "t2", "c": "t1"}, ("a", "b", "c")),
    ],
)
def test_verifier_checks_the_exact_guest_set(
    mapping: dict[str, str], expected_guests: tuple[str, ...] | None
) -> None:
    violations = verify_assignments(PROBLEM, pairs(mapping))

    if expected_guests is None:
        assert violations == ()
    else:
        [violation] = [v for v in violations if v.rule == "LOCK"]
        assert violation.guest_ids == expected_guests
        assert (violation.table_ids, violation.constraint_id) == (("t1",), "L")


def test_excluded_guest_at_a_locked_table_breaks_the_lock_too() -> None:
    violations = verify_assignments(PROBLEM, pairs({"a": "t1", "b": "t1", "c": "t2", "x": "t1"}))

    assert [v.rule for v in violations] == ["EXCLUDED_GUEST_SEATED", "LOCK"]


# --- prechecks (each a proof of infeasibility) ----------------------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        (
            {"tables": (SolverTable("t1", 3, is_active=False), SolverTable("t2", 9))},
            "LOCK_ON_INACTIVE_TABLE",
        ),
        ({"tables": (SolverTable("t1", 1), SolverTable("t2", 9))}, "LOCK_OVER_CAPACITY"),
        (
            {
                "guests": guests(*"abc", accessible="a"),
                "tables": (SolverTable("t1", 3), SolverTable("t2", 9, is_accessible=True)),
            },
            "LOCK_ON_INACCESSIBLE_TABLE",
        ),
        ({"keep_apart": (SolverRelationship("k", ("a", "b")),)}, "KEEP_APART_LOCKED_TOGETHER"),
        ({"households": (SolverHousehold("h", ("a", "c")),)}, "LOCK_SPLITS_HOUSEHOLD"),
        ({"pins": (SolverPin("p", "a", "t2"),)}, "LOCK_CONFLICTS_WITH_PIN"),
        ({"pins": (SolverPin("p", "c", "t1"),)}, "LOCK_CONFLICTS_WITH_PIN"),
    ],
)
def test_lock_prechecks(kwargs: dict[str, Any], expected: str) -> None:
    values: dict[str, Any] = {
        "guests": guests(*"abc"),
        "tables": (SolverTable("t1", 3), SolverTable("t2", 9)),
        "locks": (lock("t1", "a", "b"),),
        **kwargs,
    }
    problem = SolverInput(**values)

    assert codes(problem) == [expected]
    assert solve(problem, PARAMS).status is SolverStatus.INFEASIBLE


def test_household_entirely_inside_one_lock_is_fine() -> None:
    problem = SolverInput(
        guests=guests(*"abc"),
        tables=(SolverTable("t1", 3), SolverTable("t2", 3)),
        households=(SolverHousehold("h", ("a", "b")),),
        pins=(SolverPin("p", "a", "t1"),),
        locks=(lock("t1", "a", "b"),),
    )

    assert precheck(problem) == ()
    assert solve(problem, PARAMS).status is SolverStatus.OPTIMAL


def test_household_locked_at_two_tables_is_split() -> None:
    problem = SolverInput(
        guests=guests(*"ab"),
        tables=(SolverTable("t1", 3), SolverTable("t2", 3)),
        households=(SolverHousehold("h", ("a", "b")),),
        locks=(lock("t1", "a", lock_id="L1"), lock("t2", "b", lock_id="L2")),
    )

    [finding] = precheck(problem)

    assert finding == PrecheckFinding(
        "LOCK_SPLITS_HOUSEHOLD", ("a", "b"), ("t1", "t2"), ("L1", "L2", "h")
    )


def test_empty_lock_on_an_inactive_table_is_fine() -> None:
    problem = SolverInput(
        guests=guests("a"),
        tables=(SolverTable("t1", 3, is_active=False), SolverTable("t2", 3)),
        locks=(lock("t1"),),
    )

    assert precheck(problem) == ()


# --- input validation ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("locks", "fragment"),
    [
        ((lock("t9", "a"),), "unknown table 't9'"),
        ((lock("t1", "a", "a"),), "lists a guest twice"),
        ((lock("t1", "zz"),), "unknown guest 'zz'"),
        ((lock("t1", "x"),), "excluded guest 'x'"),
        ((lock("t1", lock_id="L1"), lock("t1", lock_id="L2")), "more than one lock"),
        (
            (lock("t1", "a", lock_id="L1"), lock("t2", "a", lock_id="L2")),
            "guests in more than one lock",
        ),
        ((lock("t1", lock_id="L"), lock("t2", lock_id="L")), "duplicate lock ids"),
        ((SolverTableLock("L", "t1", ["a"]),), "must have a tuple of guests"),  # type: ignore[arg-type]
    ],
)
def test_malformed_locks_are_rejected(locks: tuple[SolverTableLock, ...], fragment: str) -> None:
    with pytest.raises(SolverInputError) as excinfo:
        SolverInput(
            guests=guests("a"),
            tables=(SolverTable("t1", 2), SolverTable("t2", 2)),
            excluded_guest_ids=frozenset({"x"}),
            locks=locks,
        )

    assert any(fragment in problem for problem in excinfo.value.problems), excinfo.value.problems
