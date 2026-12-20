"""Solver execution in the optimization-run lifecycle (P3.2; design §8.2, domain §6).

Real services and a migrated SQLite database throughout. Solver outcomes that
cannot be produced deterministically (FEASIBLE, UNKNOWN, MODEL_INVALID,
exceptions, invalid plans) are injected by wrapping or replacing the
``solve`` function the executor calls; everything else is the real CP-SAT path.
"""

import dataclasses
import uuid
from collections.abc import Callable
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.exceptions import DomainValidationError, SolverBusyError
from app.models import (
    Assignment,
    InputSnapshot,
    OptimizationRun,
    OptimizationRunBaseline,
    PlanMetric,
    PlanPublication,
    SeatingPlan,
)
from app.models.enums import (
    AttendanceStatus,
    FailureCode,
    PlanSource,
    RunMode,
    RunStatus,
    SolverStatus,
    StabilityMode,
)
from app.services import event_inputs as inputs
from app.services import optimization_runs, run_execution
from app.services.events import EventRef, archive_event, load_event
from app.services.optimization_runs import RunRequest
from app.services.plans import (
    current_publication,
    is_plan_stale,
    plan_assignment_map,
    publish_plan,
)
from app.services.snapshots import snapshot_hash
from app.services.solver_adapter import solver_input_from_snapshot
from app.services.solver_limits import SolverLimits, SolveSlots
from app.solver import (
    SOLVER_VERSION,
    SolutionVerificationError,
    SolverAssignment,
    SolverInput,
    SolverMetrics,
    SolverParameters,
    SolverResult,
    evaluate_objective,
    solve,
    verify_assignments,
)
from app.solver import SolverStatus as EngineStatus

CONFIRMED = AttendanceStatus.CONFIRMED
DECLINED = AttendanceStatus.DECLINED
LIMITS = SolverLimits.from_settings(Settings(_env_file=None))

type Solve = Callable[[SolverInput, SolverParameters], SolverResult]


def request(mode: RunMode = RunMode.INITIAL, **kw: Any) -> RunRequest:
    values: dict[str, Any] = {
        "mode": mode,
        "objective_weights": {},
        "random_seed": 7,
        "solver_version": "caller-value",
    }
    if mode is RunMode.REPLAN:
        values["stability_mode"] = StabilityMode.SOFT
    values.update(kw)
    return RunRequest(**values)


@pytest.fixture
def slots() -> SolveSlots:
    return SolveSlots(LIMITS)


@pytest.fixture
def execute(world: Any, slots: SolveSlots) -> Callable[..., OptimizationRun]:
    def run(req: RunRequest | None = None, *, using: SolveSlots | None = None) -> OptimizationRun:
        result: OptimizationRun = world.apply(
            run_execution.execute_run,
            req or request(),
            limits=LIMITS,
            slots=using or slots,
        )
        return result

    return run


@pytest.fixture
def event(world: Any) -> dict[str, Any]:
    """Garden table T1 (zone G, 2 seats), hall table T2 (2 seats), guests A, B, C.

    A prefers the garden; B wants to sit with C.
    """
    world.apply(inputs.create_venue, name="Hall")
    garden = world.apply(inputs.create_zone, name="Garden")
    t1 = world.apply(inputs.create_table, label="T1", capacity=2, zone_id=garden.id)
    t2 = world.apply(inputs.create_table, label="T2", capacity=2)
    a = world.apply(inputs.create_guest, full_name="A", attendance_status=CONFIRMED)
    b = world.apply(inputs.create_guest, full_name="B", attendance_status=CONFIRMED)
    c = world.apply(inputs.create_guest, full_name="C", attendance_status=CONFIRMED)
    world.apply(inputs.add_preferred_zone, a.id, garden.id)
    world.apply(inputs.add_companion, b.id, c.id)
    return {"t1": t1, "t2": t2, "a": a, "b": b, "c": c, "garden": garden}


@pytest.fixture
def patch_solve(monkeypatch: pytest.MonkeyPatch) -> Callable[[Solve], None]:
    def install(replacement: Solve) -> None:
        monkeypatch.setattr(run_execution, "solve", replacement)

    return install


def count(db: Session, model: type[Any]) -> int:
    return db.execute(sa.select(sa.func.count()).select_from(model)).scalar_one()


def plans_of(db: Session, run: OptimizationRun) -> list[SeatingPlan]:
    statement = sa.select(SeatingPlan).where(SeatingPlan.optimization_run_id == run.id)
    return list(db.execute(statement).scalars())


def metrics_of(db: Session, plan: SeatingPlan) -> dict[str, PlanMetric]:
    rows = db.execute(sa.select(PlanMetric).where(PlanMetric.plan_id == plan.id)).scalars()
    return {m.metric_key: m for m in rows}


def assert_no_plan_data(db: Session) -> None:
    assert (count(db, SeatingPlan), count(db, Assignment), count(db, PlanMetric)) == (0, 0, 0)


def assert_failed(run: OptimizationRun, code: FailureCode) -> None:
    assert run.status is RunStatus.FAILED
    assert run.failure_code is code
    assert run.solver_status is None
    assert run.finished_at is not None
    assert run.diagnosis is None  # never error text


def with_status(status: EngineStatus) -> Solve:
    """The real solve, reported with another solution status."""

    def fake(problem: SolverInput, parameters: SolverParameters) -> SolverResult:
        return dataclasses.replace(solve(problem, parameters), status=status)

    return fake


def no_solution(status: EngineStatus) -> Solve:
    def fake(problem: SolverInput, parameters: SolverParameters) -> SolverResult:
        return SolverResult(status, SolverMetrics(wall_time_seconds=0.25))

    return fake


# --- successful outcomes ----------------------------------------------------------------


def test_optimal_run_stores_one_validated_candidate_plan(
    db: Session, world: Any, event: dict[str, Any], execute: Callable[..., OptimizationRun]
) -> None:
    run = execute()

    assert run.status is RunStatus.SUCCEEDED and run.solver_status is SolverStatus.OPTIMAL
    assert run.failure_code is None and run.finished_at is not None
    assert run.objective_weights == {"preferred_zone": 10, "companion": 10, "stability": 30}
    assert run.solver_version == SOLVER_VERSION  # what actually solved, not the caller's value
    assert (run.time_limit_seconds, run.num_workers, run.random_seed) == (10.0, 1, 7)
    [plan] = plans_of(db, run)
    assert plan.source is PlanSource.SOLVER and plan.alternative_rank == 1
    assert plan.solver_status is SolverStatus.OPTIMAL
    assert plan.input_snapshot_id == run.input_snapshot_id
    seating = plan_assignment_map(db, plan.id)
    a, b, c = (str(event[k].id) for k in "abc")
    assert seating[a] == str(event["t1"].id)  # A in the garden
    assert seating[b] == seating[c]  # B with C
    assert plan.objective_value == run.best_objective == run.best_bound == 20.0
    snapshot = db.get_one(InputSnapshot, run.input_snapshot_id).snapshot
    problem = solver_input_from_snapshot(snapshot)
    pairs = [SolverAssignment(g, t) for g, t in seating.items()]
    assert verify_assignments(problem, pairs) == ()
    breakdown = evaluate_objective(problem, pairs)
    metrics = metrics_of(db, plan)
    assert set(metrics) == {
        "objective.preferred_zone",
        "objective.companion",
        "objective.stability",
    }
    for term in breakdown.terms:
        metric = metrics[f"objective.{term.key.value}"]
        assert metric.value == term.contribution and metric.details == term.as_dict()
    assert sum(m.value for m in metrics.values()) == plan.objective_value
    explanations = db.execute(sa.select(Assignment.explanation)).scalars().all()
    assert set(map(str, explanations)) == {str({"placement": "SOLVER"})}


def test_feasible_run_is_a_success_with_a_plan(
    db: Session,
    event: dict[str, Any],
    execute: Callable[..., OptimizationRun],
    patch_solve: Callable[[Solve], None],
) -> None:
    patch_solve(with_status(EngineStatus.FEASIBLE))

    run = execute()

    assert run.status is RunStatus.SUCCEEDED and run.solver_status is SolverStatus.FEASIBLE
    [plan] = plans_of(db, run)
    assert plan.solver_status is SolverStatus.FEASIBLE


def test_identical_requests_give_identical_plans(
    db: Session, event: dict[str, Any], execute: Callable[..., OptimizationRun]
) -> None:
    first, second = execute(), execute()

    [p1], [p2] = plans_of(db, first), plans_of(db, second)
    assert plan_assignment_map(db, p1.id) == plan_assignment_map(db, p2.id)
    assert (p1.version_number, p2.version_number) == (1, 2)


def test_recorded_weights_are_the_weights_used(
    db: Session, event: dict[str, Any], execute: Callable[..., OptimizationRun]
) -> None:
    run = execute(request(objective_weights={"preferred_zone": 0, "companion": 3}))

    assert run.objective_weights == {"preferred_zone": 0, "companion": 3, "stability": 30}
    [plan] = plans_of(db, run)
    metrics = metrics_of(db, plan)
    assert metrics["objective.preferred_zone"].value == 0
    assert metrics["objective.companion"].details["weight"] == 3  # type: ignore[index]
    assert plan.objective_value == 3.0


# --- outcomes without a plan --------------------------------------------------------------


def test_infeasible_run_succeeds_without_plans(
    db: Session, world: Any, event: dict[str, Any], execute: Callable[..., OptimizationRun]
) -> None:
    d = world.apply(inputs.create_guest, full_name="D", attendance_status=CONFIRMED)
    e = world.apply(inputs.create_guest, full_name="E", attendance_status=CONFIRMED)
    assert d and e  # five guests, four seats: the precheck proves it

    run = execute()

    assert run.status is RunStatus.SUCCEEDED and run.solver_status is SolverStatus.INFEASIBLE
    assert run.failure_code is None and run.best_objective is None
    assert run.diagnosis is None  # diagnosis (BR-SOL-6) is not built yet
    assert_no_plan_data(db)


def test_cp_sat_infeasible_run_succeeds_without_plans(
    db: Session, world: Any, event: dict[str, Any], execute: Callable[..., OptimizationRun]
) -> None:
    a, b, c = event["a"], event["b"], event["c"]
    for x, y in ((a, b), (b, c), (a, c)):  # three mutual enemies, two tables
        world.apply(inputs.add_keep_apart, x.id, y.id)

    run = execute()

    assert run.solver_status is SolverStatus.INFEASIBLE and run.status is RunStatus.SUCCEEDED
    assert_no_plan_data(db)


def test_unknown_run_succeeds_without_plans(
    db: Session,
    event: dict[str, Any],
    execute: Callable[..., OptimizationRun],
    patch_solve: Callable[[Solve], None],
) -> None:
    patch_solve(no_solution(EngineStatus.UNKNOWN))

    run = execute()

    assert run.status is RunStatus.SUCCEEDED and run.solver_status is SolverStatus.UNKNOWN
    assert run.wall_time_seconds == 0.25
    assert_no_plan_data(db)


# --- failures -------------------------------------------------------------------------------


def test_model_invalid_fails_the_run(
    db: Session,
    event: dict[str, Any],
    execute: Callable[..., OptimizationRun],
    patch_solve: Callable[[Solve], None],
) -> None:
    patch_solve(no_solution(EngineStatus.MODEL_INVALID))

    run = execute()

    assert_failed(run, FailureCode.MODEL_INVALID)
    assert run.wall_time_seconds == 0.25
    assert_no_plan_data(db)


def test_unexpected_solver_exception_fails_the_run_without_leaking_it(
    db: Session,
    event: dict[str, Any],
    execute: Callable[..., OptimizationRun],
    patch_solve: Callable[[Solve], None],
    caplog: pytest.LogCaptureFixture,
) -> None:
    def explode(problem: SolverInput, parameters: SolverParameters) -> SolverResult:
        raise RuntimeError("secret internals")

    patch_solve(explode)

    run = execute()

    assert_failed(run, FailureCode.INTERNAL_ERROR)
    assert "secret internals" not in str(db.execute(sa.select(OptimizationRun.__table__)).all())
    assert any("the solve failed" in r.getMessage() for r in caplog.records)  # logged only
    assert_no_plan_data(db)


def test_solver_side_verification_failure_fails_the_run(
    db: Session,
    event: dict[str, Any],
    execute: Callable[..., OptimizationRun],
    patch_solve: Callable[[Solve], None],
) -> None:
    def invalid(problem: SolverInput, parameters: SolverParameters) -> SolverResult:
        raise SolutionVerificationError(())

    patch_solve(invalid)

    run = execute()

    assert_failed(run, FailureCode.VALIDATION_FAILED)
    assert_no_plan_data(db)


def test_invalid_plan_is_caught_by_the_independent_validator(
    db: Session,
    event: dict[str, Any],
    execute: Callable[..., OptimizationRun],
    patch_solve: Callable[[Solve], None],
) -> None:
    def overfull(problem: SolverInput, parameters: SolverParameters) -> SolverResult:
        # Everyone at one 2-seat table: violates HC-2, bypassing the solver's own check.
        table = problem.tables[0].id
        seats = tuple(SolverAssignment(g.id, table) for g in problem.guests)
        return SolverResult(
            EngineStatus.OPTIMAL,
            SolverMetrics(wall_time_seconds=0.1),
            assignments=seats,
            objective_value=0.0,
            best_bound=0.0,
            objective=evaluate_objective(problem, seats),
        )

    patch_solve(overfull)

    run = execute()

    assert_failed(run, FailureCode.VALIDATION_FAILED)
    assert run.wall_time_seconds == 0.1
    assert_no_plan_data(db)


def test_persistence_failure_rolls_back_all_plan_data(
    db: Session,
    event: dict[str, Any],
    execute: Callable[..., OptimizationRun],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing_finalize(*args: Any, **kwargs: Any) -> None:
        # Plans, assignments and metrics are already flushed at this point.
        assert count(db, SeatingPlan) == 1 and count(db, Assignment) == 3
        raise RuntimeError("disk full")

    monkeypatch.setattr(optimization_runs, "_finalize", failing_finalize)

    run = execute()

    assert_failed(run, FailureCode.INTERNAL_ERROR)
    assert_no_plan_data(db)


def test_a_run_left_unfinalisable_stays_running_for_the_abandoned_path(
    db: Session,
    event: dict[str, Any],
    execute: Callable[..., OptimizationRun],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("database gone")

    monkeypatch.setattr(optimization_runs, "_finalize", broken)
    monkeypatch.setattr(run_execution, "_fail_unfinished_run", broken)

    with pytest.raises(RuntimeError):
        execute()

    [status] = db.execute(sa.select(OptimizationRun.status)).scalars().all()
    assert status is RunStatus.RUNNING  # reported as abandoned later (design §8.5)
    assert_no_plan_data(db)


def test_event_archived_during_the_solve_fails_the_run(
    db: Session,
    world: Any,
    event: dict[str, Any],
    execute: Callable[..., OptimizationRun],
    patch_solve: Callable[[Solve], None],
    session_factory: sessionmaker[Session],
) -> None:
    def archive_then_solve(problem: SolverInput, parameters: SolverParameters) -> SolverResult:
        with session_factory() as other:
            archive_event(other, world.ref, load_event(other, world.ref).revision)
        return solve(problem, parameters)

    patch_solve(archive_then_solve)

    run = execute()

    assert_failed(run, FailureCode.EVENT_ARCHIVED)
    assert_no_plan_data(db)


# --- snapshot integrity ---------------------------------------------------------------------


def test_solve_uses_only_the_immutable_snapshot(
    db: Session,
    world: Any,
    event: dict[str, Any],
    execute: Callable[..., OptimizationRun],
    patch_solve: Callable[[Solve], None],
    session_factory: sessionmaker[Session],
) -> None:
    seen: dict[str, Any] = {}

    def edit_inputs_mid_solve(problem: SolverInput, parameters: SolverParameters) -> SolverResult:
        seen["in_transaction"] = db.in_transaction()
        with session_factory() as other:  # possible only because no write lock is held
            ref: EventRef = world.ref
            late = inputs.create_guest(
                other,
                ref,
                load_event(other, ref).revision,
                full_name="Late",
                attendance_status=CONFIRMED,
            )
            seen["late"] = str(late.value.id)
            inputs.update_table(
                other,
                ref,
                load_event(other, ref).revision,
                event["t2"].id,
                capacity=1,
                is_accessible=False,
                warmth_level=0,
                is_active=False,
                zone_id=None,
            )
        return solve(problem, parameters)

    patch_solve(edit_inputs_mid_solve)

    run = execute()

    assert seen["in_transaction"] is False  # no transaction held while solving
    assert run.status is RunStatus.SUCCEEDED
    [plan] = plans_of(db, run)
    seating = plan_assignment_map(db, plan.id)
    assert seen["late"] not in seating and len(seating) == 3
    assert str(event["t2"].id) in seating.values()  # T2 was active in the snapshot
    stored = db.get_one(InputSnapshot, run.input_snapshot_id)
    assert stored.snapshot_hash == snapshot_hash(stored.snapshot)
    assert is_plan_stale(db, plan)  # results are history, immediately stale


def test_the_solver_gets_a_private_copy_of_the_snapshot(
    db: Session,
    event: dict[str, Any],
    execute: Callable[..., OptimizationRun],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = solver_input_from_snapshot

    def vandal(content: dict[str, Any], **kwargs: Any) -> SolverInput:
        problem = real(content, **kwargs)
        content["guests"].clear()
        content["tables"][0]["capacity"] = 99
        return problem

    monkeypatch.setattr(run_execution, "solver_input_from_snapshot", vandal)

    run = execute()

    db.expire_all()
    stored = db.get_one(InputSnapshot, run.input_snapshot_id)
    assert len(stored.snapshot["guests"]) == 3
    assert stored.snapshot_hash == snapshot_hash(stored.snapshot)


# --- replanning ---------------------------------------------------------------------------


@pytest.fixture
def published(
    db: Session, world: Any, event: dict[str, Any], execute: Callable[..., OptimizationRun]
) -> SeatingPlan:
    [plan] = plans_of(db, execute())
    world.apply(publish_plan, plan.id)
    return plan


def test_replan_keeps_the_baseline_and_honours_table_locks(
    db: Session,
    world: Any,
    event: dict[str, Any],
    published: SeatingPlan,
    execute: Callable[..., OptimizationRun],
) -> None:
    baseline = plan_assignment_map(db, published.id)
    locked_table = baseline[str(event["a"].id)]
    world.apply(inputs.lock_table, uuid.UUID(locked_table))
    world.apply(inputs.create_table, label="T3", capacity=4)
    world.apply(inputs.create_guest, full_name="D", attendance_status=CONFIRMED)

    run = execute(request(RunMode.REPLAN))

    assert run.status is RunStatus.SUCCEEDED and run.solver_status is SolverStatus.OPTIMAL
    base_row = db.execute(
        sa.select(OptimizationRunBaseline).where(
            OptimizationRunBaseline.optimization_run_id == run.id
        )
    ).scalar_one()
    assert base_row.baseline_plan_id == published.id
    [plan] = plans_of(db, run)
    seating = plan_assignment_map(db, plan.id)
    at_lock = {g for g, t in seating.items() if t == locked_table}
    assert at_lock == {g for g, t in baseline.items() if t == locked_table}  # HC-7
    assert all(seating[g] == t for g, t in baseline.items())  # nobody needlessly moved
    metrics = metrics_of(db, plan)
    movement = {k: metrics[k].value for k in run_execution.MOVEMENT_METRICS}
    assert movement == {"kept": 3, "moved": 0, "forced_moves": 0, "newly_seated": 1, "removed": 0}
    assert current_publication(db, run.event_id).plan_id == published.id  # type: ignore[union-attr]


def test_replan_counts_forced_and_removed_guests(
    db: Session,
    world: Any,
    event: dict[str, Any],
    published: SeatingPlan,
    execute: Callable[..., OptimizationRun],
) -> None:
    baseline = plan_assignment_map(db, published.id)
    a, b, c = event["a"], event["b"], event["c"]
    pinned_elsewhere = next(
        t for t in (event["t1"], event["t2"]) if str(t.id) != baseline[str(a.id)]
    )
    world.apply(inputs.pin_guest, a.id, pinned_elsewhere.id)
    declined = b if baseline[str(b.id)] != baseline[str(a.id)] else c
    world.apply(
        inputs.update_guest_seating,
        declined.id,
        attendance_status=DECLINED,
        requires_accessible_seating=False,
    )

    run = execute(request(RunMode.REPLAN))

    [plan] = plans_of(db, run)
    metrics = metrics_of(db, plan)
    assert metrics["forced_moves"].value == 1 and metrics["removed"].value == 1
    assert plan_assignment_map(db, plan.id)[str(a.id)] == str(pinned_elsewhere.id)
    assert str(declined.id) not in plan_assignment_map(db, plan.id)
    assert metrics["objective.stability"].value == -30 * metrics["moved"].value


def test_replan_lock_conflict_is_infeasible(
    db: Session,
    world: Any,
    event: dict[str, Any],
    published: SeatingPlan,
    execute: Callable[..., OptimizationRun],
) -> None:
    baseline = plan_assignment_map(db, published.id)
    a = event["a"]
    locked = uuid.UUID(baseline[str(a.id)])
    other = next(t for t in (event["t1"], event["t2"]) if t.id != locked)
    world.apply(inputs.lock_table, locked)
    world.apply(inputs.pin_guest, a.id, other.id)  # contradicts the lock

    run = execute(request(RunMode.REPLAN))

    assert run.status is RunStatus.SUCCEEDED and run.solver_status is SolverStatus.INFEASIBLE
    assert plans_of(db, run) == []


def test_replan_without_a_publication_is_rejected_and_writes_nothing(
    db: Session, event: dict[str, Any], execute: Callable[..., OptimizationRun]
) -> None:
    with pytest.raises(DomainValidationError):
        execute(request(RunMode.REPLAN))

    assert count(db, OptimizationRun) == 0 and count(db, InputSnapshot) == 0


# --- publication ----------------------------------------------------------------------------


def test_runs_never_publish(
    db: Session, world: Any, event: dict[str, Any], execute: Callable[..., OptimizationRun]
) -> None:
    execute()
    assert count(db, PlanPublication) == 0

    revision_before = world.revision
    [plan] = plans_of(db, execute())
    assert count(db, PlanPublication) == 0
    assert world.revision == revision_before  # results do not bump the client revision

    world.apply(publish_plan, plan.id)  # explicit publication still works
    assert current_publication(db, plan.event_id).plan_id == plan.id  # type: ignore[union-attr]


# --- request validation ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"objective_weights": {"warmth": 1}}, "invalid_objective_weights"),
        ({"objective_weights": {"companion": -1}}, "invalid_objective_weights"),
        ({"objective_weights": {"companion": 1.5}}, "invalid_objective_weights"),
        ({"requested_alternatives": 2}, "not_supported"),
        ({"min_alternative_difference": 1}, "not_supported"),
        ({"time_limit_seconds": 31.0}, "limit_exceeded"),
        ({"num_workers": 5}, "limit_exceeded"),
        ({"random_seed": -1}, None),
    ],
)
def test_unsupported_or_invalid_requests_are_rejected_before_writing(
    db: Session,
    event: dict[str, Any],
    execute: Callable[..., OptimizationRun],
    overrides: dict[str, Any],
    reason: str | None,
) -> None:
    with pytest.raises(DomainValidationError) as excinfo:
        execute(request(**overrides))

    assert excinfo.value.details.get("reason") == reason
    assert count(db, OptimizationRun) == 0 and count(db, InputSnapshot) == 0


@pytest.mark.parametrize("mode", [StabilityMode.FREEZE_UNAFFECTED, StabilityMode.MAX_MOVES])
def test_unimplemented_stability_modes_are_rejected(
    db: Session,
    event: dict[str, Any],
    published: SeatingPlan,
    execute: Callable[..., OptimizationRun],
    mode: StabilityMode,
) -> None:
    max_moves = 1 if mode is StabilityMode.MAX_MOVES else None
    runs_before = count(db, OptimizationRun)

    with pytest.raises(DomainValidationError) as excinfo:
        execute(request(RunMode.REPLAN, stability_mode=mode, max_moves=max_moves))

    assert excinfo.value.details == {"reason": "not_supported", "option": "stability_mode"}
    assert count(db, OptimizationRun) == runs_before


# --- concurrency ----------------------------------------------------------------------------


@pytest.fixture
def one_slot() -> SolveSlots:
    return SolveSlots(dataclasses.replace(LIMITS, max_concurrent_solves=1))


def test_saturated_slots_reject_before_writing(
    db: Session,
    event: dict[str, Any],
    execute: Callable[..., OptimizationRun],
    one_slot: SolveSlots,
) -> None:
    with one_slot.slot(), pytest.raises(SolverBusyError) as excinfo:
        execute(using=one_slot)

    assert excinfo.value.retry_after_seconds == 10
    assert count(db, OptimizationRun) == 0 and count(db, InputSnapshot) == 0


def test_a_slot_is_held_during_the_solve(
    event: dict[str, Any],
    execute: Callable[..., OptimizationRun],
    one_slot: SolveSlots,
    patch_solve: Callable[[Solve], None],
) -> None:
    def second_request_meanwhile(
        problem: SolverInput, parameters: SolverParameters
    ) -> SolverResult:
        with pytest.raises(SolverBusyError), one_slot.slot():
            pass  # pragma: no cover - the slot is taken
        return solve(problem, parameters)

    patch_solve(second_request_meanwhile)

    assert execute(using=one_slot).status is RunStatus.SUCCEEDED


def _slot_is_free(slots: SolveSlots) -> bool:
    with slots.slot():
        return True


def test_the_slot_is_released_after_success_failure_and_rejection(
    db: Session,
    event: dict[str, Any],
    execute: Callable[..., OptimizationRun],
    one_slot: SolveSlots,
    patch_solve: Callable[[Solve], None],
) -> None:
    execute(using=one_slot)
    assert _slot_is_free(one_slot)

    def explode(problem: SolverInput, parameters: SolverParameters) -> SolverResult:
        raise RuntimeError("boom")

    patch_solve(explode)
    assert execute(using=one_slot).status is RunStatus.FAILED
    assert _slot_is_free(one_slot)

    with pytest.raises(DomainValidationError):
        execute(request(RunMode.REPLAN), using=one_slot)  # 422 from Tx 1: no publication
    assert _slot_is_free(one_slot)
