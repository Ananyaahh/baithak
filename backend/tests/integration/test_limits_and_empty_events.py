"""Zero-included-guest rejection (D29), solver limits (BR-LIM, D30) and lock
reference filtering through the services (D28)."""

import dataclasses
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import DomainValidationError
from app.models import InputSnapshot, OptimizationRun, SeatingPlan
from app.models.enums import AttendanceStatus, RunMode, SolverStatus
from app.services import event_inputs as inputs
from app.services.optimization_runs import (
    PlanCandidate,
    RunOutcome,
    RunRequest,
    record_run_results,
    start_run,
)
from app.services.plans import create_manual_plan, plan_assignment_map
from app.services.solver_limits import SolverLimits

CONFIRMED = AttendanceStatus.CONFIRMED
LIMITS = SolverLimits.from_settings(Settings(_env_file=None))


def request(**kw: Any) -> RunRequest:
    values: dict[str, Any] = {
        "mode": RunMode.INITIAL,
        "objective_weights": {},
        "random_seed": 0,
        "solver_version": "9.15",
    }
    values.update(kw)
    return RunRequest(**values)


def count(db: Session, model: type[Any]) -> int:
    return db.execute(sa.select(sa.func.count()).select_from(model)).scalar_one()


def seat_everyone(world: Any) -> dict[str, Any]:
    world.apply(inputs.create_venue, name="Hall")
    t1 = world.apply(inputs.create_table, label="T1", capacity=3)
    t2 = world.apply(inputs.create_table, label="T2", capacity=3)
    a = world.apply(inputs.create_guest, full_name="A", attendance_status=CONFIRMED)
    b = world.apply(inputs.create_guest, full_name="B", attendance_status=CONFIRMED)
    return {"t1": t1, "t2": t2, "a": a, "b": b}


def stored_plan(db: Session, world: Any, mapping: dict[Any, Any]) -> SeatingPlan:
    run = world.apply(start_run, request(), limits=LIMITS)
    record_run_results(
        db,
        world.ref,
        run.id,
        RunOutcome(
            solver_status=SolverStatus.OPTIMAL,
            plans=[
                PlanCandidate(SolverStatus.OPTIMAL, 0.0, {g.id: t.id for g, t in mapping.items()})
            ],
        ),
    )
    return db.execute(
        sa.select(SeatingPlan).where(SeatingPlan.optimization_run_id == run.id)
    ).scalar_one()


def assert_nothing_stored(db: Session) -> None:
    assert (count(db, OptimizationRun), count(db, InputSnapshot)) == (0, 0)


# --- D29: no included guests ------------------------------------------------------------------


def test_optimization_without_guests_is_rejected(db: Session, world: Any) -> None:
    world.apply(inputs.create_venue, name="Hall")
    world.apply(inputs.create_table, label="T1", capacity=3)

    with pytest.raises(DomainValidationError) as excinfo:
        start_run(db, world.ref, world.revision, request(), limits=LIMITS)

    assert excinfo.value.details == {"reason": "no_included_guests"}
    assert_nothing_stored(db)


def test_only_invited_guests_count_as_no_included_guests(db: Session, world: Any) -> None:
    world.apply(inputs.create_venue, name="Hall")
    world.apply(inputs.create_table, label="T1", capacity=3)
    world.apply(inputs.create_guest, full_name="Maybe")  # INVITED

    with pytest.raises(DomainValidationError) as excinfo:
        start_run(db, world.ref, world.revision, request(), limits=LIMITS)
    assert excinfo.value.details["reason"] == "no_included_guests"

    # Explicitly including invited guests is the organizer's choice, not a fallback.
    run = start_run(db, world.ref, world.revision, request(include_invited=True), limits=LIMITS)
    assert run.id is not None


def test_manual_plan_without_included_guests_is_rejected(db: Session, world: Any) -> None:
    s = seat_everyone(world)
    base = stored_plan(db, world, {s["a"]: s["t1"], s["b"]: s["t1"]})
    for guest in (s["a"], s["b"]):
        world.apply(
            inputs.update_guest_seating,
            guest.id,
            attendance_status=AttendanceStatus.CANCELLED,
            requires_accessible_seating=False,
        )
    plans = count(db, SeatingPlan)

    with pytest.raises(DomainValidationError) as excinfo:
        create_manual_plan(db, world.ref, world.revision, base.id, {})

    assert excinfo.value.details == {"reason": "no_included_guests"}
    assert count(db, SeatingPlan) == plans


# --- BR-LIM-2: time and worker limits -------------------------------------------------------------


def test_defaults_are_recorded_when_omitted(db: Session, world: Any) -> None:
    seat_everyone(world)

    run = world.apply(start_run, request(), limits=LIMITS)

    assert (run.time_limit_seconds, run.num_workers) == (10.0, 1)


def test_values_up_to_the_maximum_are_accepted(db: Session, world: Any) -> None:
    seat_everyone(world)

    run = world.apply(start_run, request(time_limit_seconds=30, num_workers=4), limits=LIMITS)

    assert (run.time_limit_seconds, run.num_workers) == (30.0, 4)


@pytest.mark.parametrize(
    ("kw", "limit", "actual"),
    [
        ({"time_limit_seconds": 30.5}, "solver_max_time_limit_seconds", 30.5),
        ({"num_workers": 5}, "solver_max_workers", 5),
    ],
)
def test_values_above_the_maximum_are_rejected_not_capped(
    db: Session, world: Any, kw: dict[str, Any], limit: str, actual: float
) -> None:
    seat_everyone(world)

    with pytest.raises(DomainValidationError) as excinfo:
        start_run(db, world.ref, world.revision, request(**kw), limits=LIMITS)

    assert excinfo.value.details == {
        "reason": "limit_exceeded",
        "limit": limit,
        "maximum": getattr(LIMITS, limit.removeprefix("solver_")),
        "actual": actual,
    }
    assert_nothing_stored(db)


@pytest.mark.parametrize(
    "kw",
    [
        {"time_limit_seconds": 0},
        {"time_limit_seconds": -1},
        {"time_limit_seconds": float("nan")},
        {"time_limit_seconds": True},
        {"num_workers": 0},
        {"num_workers": 1.5},
        {"num_workers": True},
    ],
)
def test_invalid_values_are_rejected(db: Session, world: Any, kw: dict[str, Any]) -> None:
    seat_everyone(world)

    with pytest.raises(DomainValidationError):
        start_run(db, world.ref, world.revision, request(**kw), limits=LIMITS)
    assert_nothing_stored(db)


# --- BR-LIM-4: event-size limits -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("limit", "maximum", "build"),
    [
        (
            "max_guests_per_event",
            2,
            # Excluded (invited) guests count: the limit describes the event.
            lambda w, s: w.apply(inputs.create_guest, full_name="Maybe"),
        ),
        (
            "max_tables_per_event",
            2,
            lambda w, s: w.apply(inputs.create_table, label="T3", capacity=1),
        ),
        (
            "max_table_capacity",
            3,
            lambda w, s: w.apply(inputs.create_table, label="Big", capacity=4),
        ),
        (
            "max_preferences_per_event",
            1,
            lambda w, s: [
                w.apply(inputs.add_companion, s["a"].id, s["b"].id),
                w.apply(inputs.add_companion, s["b"].id, s["a"].id),
            ],
        ),
        (
            "max_constraints_per_event",
            1,
            lambda w, s: [
                w.apply(inputs.pin_guest, s["a"].id, s["t1"].id),
                w.apply(inputs.lock_table, s["t2"].id),
            ],
        ),
    ],
)
def test_event_size_limits(db: Session, world: Any, limit: str, maximum: int, build: Any) -> None:
    s = seat_everyone(world)
    limits = dataclasses.replace(LIMITS, **{limit: maximum})
    start_run(db, world.ref, world.revision, request(), limits=limits)  # at the limit: fine
    db.execute(sa.delete(OptimizationRun))  # Core delete bypasses the history guard
    db.execute(sa.delete(InputSnapshot))
    db.commit()
    build(world, s)

    with pytest.raises(DomainValidationError) as excinfo:
        start_run(db, world.ref, world.revision, request(), limits=limits)

    assert excinfo.value.details["reason"] == "limit_exceeded"
    assert excinfo.value.details["limit"] == limit
    assert excinfo.value.details["actual"] == maximum + 1
    assert_nothing_stored(db)


def test_ignored_items_count_towards_event_size(db: Session, world: Any) -> None:
    s = seat_everyone(world)
    maybe = world.apply(inputs.create_guest, full_name="Maybe")
    world.apply(inputs.pin_guest, maybe.id, s["t1"].id)  # ignored: guest excluded
    world.apply(inputs.pin_guest, s["a"].id, s["t1"].id)
    limits = dataclasses.replace(LIMITS, max_constraints_per_event=1)

    with pytest.raises(DomainValidationError) as excinfo:
        start_run(db, world.ref, world.revision, request(), limits=limits)

    assert excinfo.value.details["actual"] == 2


# --- D28: lock reference filtering through the services ----------------------------------


def test_seat_freed_by_an_excluded_guest_at_a_locked_table_stays_empty(
    db: Session, world: Any
) -> None:
    s = seat_everyone(world)
    c = world.apply(inputs.create_guest, full_name="C", attendance_status=CONFIRMED)
    base = stored_plan(db, world, {s["a"]: s["t1"], s["b"]: s["t1"], c: s["t2"]})
    world.apply(inputs.lock_table, s["t1"].id)
    world.apply(
        inputs.update_guest_seating,
        s["b"].id,
        attendance_status=AttendanceStatus.DECLINED,
        requires_accessible_seating=False,
    )

    with pytest.raises(DomainValidationError) as excinfo:
        create_manual_plan(db, world.ref, world.revision, base.id, {c.id: s["t1"].id})
    [violation] = excinfo.value.details["violations"]
    assert violation == {"rule": "LOCK", "guest_ids": [str(c.id)], "table_ids": [str(s["t1"].id)]}

    manual = world.apply(create_manual_plan, base.id, {})
    assert plan_assignment_map(db, manual.id) == {
        str(s["a"].id): str(s["t1"].id),
        str(c.id): str(s["t2"].id),
    }
