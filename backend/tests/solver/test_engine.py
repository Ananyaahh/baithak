"""End-to-end solves. Assertions check validity, never a particular arrangement."""

import logging
import subprocess
import sys
from collections import Counter
from itertools import combinations
from typing import Any

import pytest
from ortools.sat.python import cp_model

from app.solver import (
    SolutionVerificationError,
    SolverGuest,
    SolverHousehold,
    SolverInput,
    SolverParameters,
    SolverPin,
    SolverRelationship,
    SolverResult,
    SolverStatus,
    SolverTable,
    engine,
    solve,
    verify_assignments,
)
from app.solver.builder import BuiltModel, build_model

PARAMS = SolverParameters(time_limit_seconds=10.0, num_workers=1, random_seed=42)


def guests(*ids: str, accessible: frozenset[str] = frozenset()) -> tuple[SolverGuest, ...]:
    return tuple(SolverGuest(g, requires_accessible_seating=g in accessible) for g in ids)


def tables(*capacities: int, **flags: bool) -> tuple[SolverTable, ...]:
    return tuple(SolverTable(f"t{i}", c, **flags) for i, c in enumerate(capacities, start=1))


def solved(problem: SolverInput) -> SolverResult:
    """Solve, and check the universal properties of any returned plan."""
    result = solve(problem, PARAMS)
    if result.has_solution:
        assert verify_assignments(problem, result.assignments) == ()
        assert Counter(a.guest_id for a in result.assignments) == {g.id: 1 for g in problem.guests}
    else:
        assert result.assignments == ()
    return result


def keep_apart_clique(ids: list[str]) -> tuple[SolverRelationship, ...]:
    return tuple(SolverRelationship(f"k-{a}-{b}", (a, b)) for a, b in combinations(ids, 2))


def pigeonhole(n: int) -> SolverInput:
    """n + 1 guests who must all sit apart, n tables: infeasible, but not by precheck."""
    ids = [f"g{i}" for i in range(n + 1)]
    return SolverInput(
        guests=guests(*ids), tables=tables(*[3] * n), keep_apart=keep_apart_clique(ids)
    )


def test_basic_feasible_problem() -> None:
    problem = SolverInput(guests=guests(*"abcdef"), tables=tables(2, 2, 2))

    result = solved(problem)

    assert result.status is SolverStatus.OPTIMAL
    assert result.objective_value == 0 and result.best_bound == 0  # no objective yet
    assert result.metrics.wall_time_seconds >= 0
    assert result.metrics.num_branches is not None
    assert result.precheck_findings == ()


def test_capacity_is_respected_when_it_is_exactly_enough() -> None:
    problem = SolverInput(guests=guests(*"abcdefg"), tables=tables(4, 1, 2))

    result = solved(problem)

    assert result.has_solution
    occupancy = Counter(result.assignment_map().values())
    assert occupancy == {"t1": 4, "t2": 1, "t3": 2}


def test_required_household_sits_together() -> None:
    problem = SolverInput(
        guests=guests(*"abcdef"),
        tables=tables(3, 3),
        households=(SolverHousehold("h", ("a", "c", "e")),),
    )

    seating = solved(problem).assignment_map()

    assert seating["a"] == seating["c"] == seating["e"]


def test_keep_apart_guests_never_share_a_table() -> None:
    problem = SolverInput(
        guests=guests(*"abcd"),
        tables=tables(2, 2),
        keep_apart=(SolverRelationship("k1", ("a", "b")), SolverRelationship("k2", ("c", "d"))),
    )

    seating = solved(problem).assignment_map()

    assert seating["a"] != seating["b"] and seating["c"] != seating["d"]


def test_accessibility_guest_sits_at_an_accessible_table() -> None:
    problem = SolverInput(
        guests=guests(*"abcd", accessible=frozenset({"b"})),
        tables=(
            SolverTable("t1", 3),
            SolverTable("t2", 3, is_accessible=True),
            SolverTable("t3", 3),
        ),
    )

    assert solved(problem).assignment_map()["b"] == "t2"


def test_pinned_guest_sits_at_the_pinned_table() -> None:
    problem = SolverInput(
        guests=guests(*"abcd"),
        tables=tables(2, 2, 2),
        pins=(SolverPin("p1", "c", "t3"), SolverPin("p2", "a", "t3")),
    )

    seating = solved(problem).assignment_map()

    assert seating["c"] == seating["a"] == "t3"


def test_excluded_guests_are_never_assigned() -> None:
    problem = SolverInput(
        guests=guests("a", "b"),
        tables=tables(2),
        excluded_guest_ids=frozenset({"declined", "cancelled"}),
    )

    result = solved(problem)

    assert set(result.assignment_map()) == {"a", "b"}


def test_inactive_tables_receive_nobody() -> None:
    problem = SolverInput(
        guests=guests(*"abc"),
        tables=(SolverTable("big", 10, is_active=False), SolverTable("small", 3)),
    )

    assert set(solved(problem).assignment_map().values()) == {"small"}


def test_all_constraints_together() -> None:
    problem = SolverInput(
        guests=guests(*"abcdefghij", accessible=frozenset({"d"})),
        tables=(
            SolverTable("t1", 4, is_accessible=True),
            SolverTable("t2", 4),
            SolverTable("t3", 4),
            SolverTable("t4", 8, is_active=False),
        ),
        households=(SolverHousehold("h1", ("a", "b", "c")), SolverHousehold("h2", ("d", "e"))),
        keep_apart=(SolverRelationship("k1", ("a", "d")), SolverRelationship("k2", ("f", "g"))),
        pins=(SolverPin("p1", "h", "t1"),),
        excluded_guest_ids=frozenset({"z"}),
    )

    result = solved(problem)

    assert result.status is SolverStatus.OPTIMAL


def test_conflicting_constraints_are_proven_infeasible_by_cp_sat() -> None:
    result = solved(pigeonhole(4))

    assert result.status is SolverStatus.INFEASIBLE
    assert result.precheck_findings == ()  # proven by CP-SAT, not the precheck


def test_infeasibility_beyond_the_precheck() -> None:
    # Two households of two and tables of 3 and 1 seats: total capacity fits and
    # each household fits the largest table, but no packing exists.
    problem = SolverInput(
        guests=guests(*"abcd"),
        tables=tables(3, 1),
        households=(SolverHousehold("h1", ("a", "b")), SolverHousehold("h2", ("c", "d"))),
    )

    result = solved(problem)

    assert result.status is SolverStatus.INFEASIBLE and result.precheck_findings == ()


def test_precheck_short_circuits_with_findings() -> None:
    result = solved(SolverInput(guests=guests(*"abc"), tables=tables(2)))

    assert result.status is SolverStatus.INFEASIBLE
    assert [f.code for f in result.precheck_findings] == ["INSUFFICIENT_CAPACITY"]
    assert result.metrics.num_branches is None  # CP-SAT never ran


class _ForcedStatusSolver(cp_model.CpSolver):
    """A real CP-SAT solver that solves normally, then reports a chosen status.

    A deterministic stand-in for outcomes that are otherwise timing-dependent
    (e.g. a time limit reached without a solution or a proof).
    """

    def __init__(self, forced: Any) -> None:
        super().__init__()
        self.forced = forced

    def solve(self, model: cp_model.CpModel, solution_callback: Any = None) -> Any:
        super().solve(model, solution_callback)
        return self.forced


def force_status(monkeypatch: pytest.MonkeyPatch, forced: Any) -> None:
    # The engine still configures the solver (time limit, workers, seed) itself.
    monkeypatch.setattr(cp_model, "CpSolver", lambda: _ForcedStatusSolver(forced))


FEASIBLE_PROBLEM = SolverInput(guests=guests(*"abcd"), tables=tables(2, 2))


@pytest.mark.parametrize(
    ("cp_sat_status", "expected", "has_solution"),
    [
        (cp_model.OPTIMAL, SolverStatus.OPTIMAL, True),
        (cp_model.FEASIBLE, SolverStatus.FEASIBLE, True),
        (cp_model.INFEASIBLE, SolverStatus.INFEASIBLE, False),
        (cp_model.UNKNOWN, SolverStatus.UNKNOWN, False),
        (cp_model.MODEL_INVALID, SolverStatus.MODEL_INVALID, False),
    ],
)
def test_every_cp_sat_status_maps_to_its_own_status(
    monkeypatch: pytest.MonkeyPatch, cp_sat_status: Any, expected: SolverStatus, has_solution: bool
) -> None:
    force_status(monkeypatch, cp_sat_status)

    result = solved(FEASIBLE_PROBLEM)

    # FEASIBLE is never upgraded to OPTIMAL; UNKNOWN is never downgraded to INFEASIBLE.
    assert result.status is expected
    assert result.has_solution is has_solution
    assert bool(result.assignments) is has_solution
    assert result.precheck_findings == ()


def test_parameters_reach_cp_sat() -> None:
    solver = engine._configured_solver(
        SolverParameters(time_limit_seconds=2.5, num_workers=3, random_seed=99)
    )

    assert solver.parameters.max_time_in_seconds == 2.5
    assert solver.parameters.num_workers == 3
    assert solver.parameters.random_seed == 99
    assert solver.parameters.log_search_progress is False


def test_model_invalid_is_reported_not_raised(caplog: pytest.LogCaptureFixture) -> None:
    problem = SolverInput(guests=(), tables=())
    model = cp_model.CpModel()
    model.new_int_var(5, 1, "empty_domain")  # CP-SAT rejects this model

    with caplog.at_level(logging.ERROR, logger="app.solver.engine"):
        result = engine.run_model(BuiltModel(model=model, x={}), problem, PARAMS)

    assert result.status is SolverStatus.MODEL_INVALID
    assert result.assignments == ()
    assert "empty_domain" in caplog.text


def test_invalid_solution_is_never_returned(monkeypatch: pytest.MonkeyPatch) -> None:
    problem = SolverInput(guests=guests("a", "b"), tables=tables(1, 1))

    def broken_builder(p: SolverInput) -> BuiltModel:
        built = build_model(SolverInput(guests=p.guests, tables=tables(2, 1)))
        for guest in p.guests:  # a builder defect: everyone at t1
            built.model.add(built.x[guest.id, "t1"] == 1)
        return built

    monkeypatch.setattr(engine, "build_model", broken_builder)

    with pytest.raises(SolutionVerificationError) as excinfo:
        solve(problem, PARAMS)

    assert [v["rule"] for v in excinfo.value.details["violations"]] == ["CAPACITY_EXCEEDED"]


def test_empty_problem_is_trivially_solved() -> None:
    for problem in (SolverInput(guests=(), tables=()), SolverInput(guests=(), tables=tables(4))):
        result = solved(problem)
        assert result.status is SolverStatus.OPTIMAL and result.assignments == ()


def test_guests_without_tables_are_infeasible() -> None:
    result = solved(SolverInput(guests=guests("a"), tables=()))

    assert result.status is SolverStatus.INFEASIBLE


def test_fixed_seed_and_single_worker_are_deterministic() -> None:
    problem = SolverInput(
        guests=guests(*"abcdefghijkl"),
        tables=tables(3, 3, 3, 3),
        keep_apart=keep_apart_clique(["a", "b", "c", "d"]),
    )

    runs = {solve(problem, PARAMS).assignments for _ in range(3)}

    assert len(runs) == 1


def test_solver_package_does_not_import_application_layers() -> None:
    code = (
        "import sys, app.solver\n"
        "bad = sorted(m for m in sys.modules if m.split('.')[0] in "
        "{'sqlalchemy', 'fastapi', 'starlette', 'pydantic'} or "
        "m.startswith(('app.models', 'app.db', 'app.api', 'app.services')))\n"
        "print(bad)\n"
    )
    output = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout

    assert output.strip() == "[]"
