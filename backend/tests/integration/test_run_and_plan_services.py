"""Optimization-run integrity, manual plans, publication and immutable history.

Covers domain §4.1, §4.7, §4.8, §6 to §8 and database design §6.11 to §6.17, §8 to §11.
No solver is involved: tests supply plan candidates directly.
"""

import functools
import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import ConflictError, DomainValidationError, NotFoundError
from app.models import (
    Assignment,
    InputSnapshot,
    OptimizationRun,
    OptimizationRunBaseline,
    PlanPublication,
    SeatingPlan,
)
from app.models.enums import (
    AttendanceStatus,
    FailureCode,
    GroupingRule,
    PlanSource,
    RunMode,
    RunStatus,
    SolverStatus,
    StabilityMode,
)
from app.models.immutability import ImmutableRecordError
from app.services import event_inputs as inputs
from app.services.events import archive_event, load_event
from app.services.optimization_runs import (
    PlanCandidate,
    RunOutcome,
    RunRequest,
    baseline_plan_id,
    record_run_results,
)
from app.services.optimization_runs import start_run as _start_run
from app.services.plans import (
    create_manual_plan,
    current_publication,
    is_plan_stale,
    plan_assignment_map,
    publish_plan,
)
from app.services.snapshots import GUEST_EXCLUDED, NOT_WINTER_EVENT, snapshot_hash
from app.services.solver_limits import SolverLimits

CONFIRMED = AttendanceStatus.CONFIRMED

# The provisional configured limits (D30), as the API layer will pass them.
LIMITS = SolverLimits.from_settings(Settings(_env_file=None))
start_run = functools.partial(_start_run, limits=LIMITS)


def request(mode: RunMode = RunMode.INITIAL, **kw: Any) -> RunRequest:
    values: dict[str, Any] = {
        "mode": mode,
        "objective_weights": {"zone": 1},
        "time_limit_seconds": 5.0,
        "random_seed": 7,
        "num_workers": 1,
        "solver_version": "9.15",
    }
    if mode is RunMode.REPLAN:
        values["stability_mode"] = StabilityMode.SOFT
    values.update(kw)
    return RunRequest(**values)


def setup_event(world: Any) -> dict[str, Any]:
    world.apply(inputs.create_venue, name="Hall")
    t1 = world.apply(inputs.create_table, label="T1", capacity=2)
    t2 = world.apply(inputs.create_table, label="T2", capacity=2)
    a = world.apply(inputs.create_guest, full_name="A", attendance_status=CONFIRMED)
    b = world.apply(inputs.create_guest, full_name="B", attendance_status=CONFIRMED)
    c = world.apply(inputs.create_guest, full_name="C", attendance_status=CONFIRMED)
    return {"t1": t1, "t2": t2, "a": a, "b": b, "c": c}


def candidate(
    mapping: dict[Any, Any], status: SolverStatus = SolverStatus.OPTIMAL
) -> PlanCandidate:
    return PlanCandidate(
        solver_status=status,
        objective_value=1.0,
        assignments={g.id: t.id for g, t in mapping.items()},
        metrics={"preferred_zone_ratio": 1.0},
    )


def solved_plan(db: Session, world: Any, s: dict[str, Any], **kw: Any) -> SeatingPlan:
    """Run INITIAL and store one plan: A,B at T1; C at T2."""
    run = world.apply(start_run, request(**kw))
    record_run_results(
        db,
        world.ref,
        run.id,
        RunOutcome(
            solver_status=SolverStatus.OPTIMAL,
            plans=[candidate({s["a"]: s["t1"], s["b"]: s["t1"], s["c"]: s["t2"]})],
        ),
    )
    return db.execute(
        sa.select(SeatingPlan).where(SeatingPlan.optimization_run_id == run.id)
    ).scalar_one()


def count(db: Session, model: type[Any]) -> int:
    return db.execute(sa.select(sa.func.count()).select_from(model)).scalar_one()


# --- runs --------------------------------------------------------------------------


def test_start_run_records_snapshot_without_changing_revisions(db: Session, world: Any) -> None:
    setup_event(world)
    before = (world.revision, load_event(db, world.ref).input_revision)

    run = start_run(db, world.ref, world.revision, request())

    event = load_event(db, world.ref)
    assert (event.revision, event.input_revision) == before
    assert run.status is RunStatus.RUNNING
    snapshot = db.get_one(InputSnapshot, run.input_snapshot_id)
    assert snapshot.input_revision == event.input_revision
    assert snapshot.snapshot_hash == snapshot_hash(snapshot.snapshot)
    assert len(snapshot.snapshot["guests"]) == 3


def test_start_run_requires_expected_revision(db: Session, world: Any) -> None:
    setup_event(world)

    with pytest.raises(ConflictError):
        start_run(db, world.ref, world.revision - 1, request())
    assert count(db, OptimizationRun) == 0


def test_replanning_without_a_published_plan_is_rejected(db: Session, world: Any) -> None:
    setup = setup_event(world)
    solved_plan(db, world, setup)  # stored, but not published

    with pytest.raises(DomainValidationError) as excinfo:
        start_run(db, world.ref, world.revision, request(RunMode.REPLAN))

    assert excinfo.value.details == {"reason": "no_published_plan"}
    assert count(db, OptimizationRun) == 1  # only the initial run; nothing partial
    assert count(db, InputSnapshot) == 1


def test_replanning_run_gets_the_published_plan_as_baseline(db: Session, world: Any) -> None:
    setup = setup_event(world)
    plan = solved_plan(db, world, setup)
    world.apply(publish_plan, plan.id)

    run = world.apply(start_run, request(RunMode.REPLAN))

    assert baseline_plan_id(db, run) == plan.id
    assert count(db, OptimizationRunBaseline) == 1


@pytest.mark.parametrize(
    "bad",
    [
        {"mode": RunMode.REPLAN, "stability_mode": None},
        {"stability_mode": StabilityMode.SOFT},
        {"mode": RunMode.REPLAN, "stability_mode": StabilityMode.MAX_MOVES},
        {"requested_alternatives": 4},
    ],
)
def test_invalid_run_requests_are_rejected(db: Session, world: Any, bad: dict[str, Any]) -> None:
    with pytest.raises(DomainValidationError):
        start_run(db, world.ref, world.revision, request(**bad))


def test_solver_plans_use_the_runs_snapshot(db: Session, world: Any) -> None:
    setup = setup_event(world)
    run = world.apply(start_run, request(requested_alternatives=2))
    world.apply(
        inputs.create_guest, full_name="Late", attendance_status=CONFIRMED
    )  # inputs move on

    record_run_results(
        db,
        world.ref,
        run.id,
        RunOutcome(
            solver_status=SolverStatus.FEASIBLE,
            plans=[
                candidate(
                    {setup["a"]: setup["t1"], setup["b"]: setup["t1"], setup["c"]: setup["t2"]}
                ),
                candidate(
                    {setup["a"]: setup["t2"], setup["b"]: setup["t2"], setup["c"]: setup["t1"]},
                    SolverStatus.FEASIBLE,
                ),
            ],
        ),
    )

    plans = (
        db.execute(sa.select(SeatingPlan).order_by(SeatingPlan.alternative_rank)).scalars().all()
    )
    assert [p.input_snapshot_id for p in plans] == [run.input_snapshot_id] * 2
    assert [(p.version_number, p.alternative_rank) for p in plans] == [(1, 1), (2, 2)]
    assert all(is_plan_stale(db, p) for p in plans)  # inputs changed during the solve
    db.refresh(run)
    assert run.status is RunStatus.SUCCEEDED and run.solver_status is SolverStatus.FEASIBLE


def test_invalid_solver_plan_fails_the_run_and_stores_nothing(db: Session, world: Any) -> None:
    setup = setup_event(world)
    run = world.apply(start_run, request())

    # Three guests at a two-seat table.
    result = record_run_results(
        db,
        world.ref,
        run.id,
        RunOutcome(
            solver_status=SolverStatus.OPTIMAL,
            plans=[
                candidate(
                    {setup["a"]: setup["t1"], setup["b"]: setup["t1"], setup["c"]: setup["t1"]}
                )
            ],
        ),
    )

    assert result.status is RunStatus.FAILED
    assert result.failure_code is FailureCode.VALIDATION_FAILED
    assert count(db, SeatingPlan) == 0 and count(db, Assignment) == 0


def test_infeasible_run_stores_diagnosis_and_no_plans(db: Session, world: Any) -> None:
    setup_event(world)
    run = world.apply(start_run, request())

    result = record_run_results(
        db,
        world.ref,
        run.id,
        RunOutcome(solver_status=SolverStatus.INFEASIBLE, diagnosis={"conflicts": ["capacity"]}),
    )

    assert result.status is RunStatus.SUCCEEDED
    assert result.diagnosis == {"conflicts": ["capacity"]}
    assert count(db, SeatingPlan) == 0


def test_run_is_finalized_only_once(db: Session, world: Any) -> None:
    setup_event(world)
    run = world.apply(start_run, request())
    record_run_results(db, world.ref, run.id, RunOutcome(solver_status=SolverStatus.UNKNOWN))

    with pytest.raises(ConflictError):
        record_run_results(db, world.ref, run.id, RunOutcome(solver_status=SolverStatus.UNKNOWN))


def test_event_archived_during_solve_fails_the_run(db: Session, world: Any) -> None:
    setup = setup_event(world)
    run = world.apply(start_run, request())
    world.apply(archive_event)

    result = record_run_results(
        db,
        world.ref,
        run.id,
        RunOutcome(
            solver_status=SolverStatus.OPTIMAL,
            plans=[
                candidate(
                    {setup["a"]: setup["t1"], setup["b"]: setup["t1"], setup["c"]: setup["t2"]}
                )
            ],
        ),
    )

    assert (result.status, result.failure_code) == (RunStatus.FAILED, FailureCode.EVENT_ARCHIVED)
    assert count(db, SeatingPlan) == 0


def test_run_of_another_event_is_not_found(db: Session, world: Any, new_world: Any) -> None:
    setup_event(world)
    run = world.apply(start_run, request())
    other = new_world(db)

    with pytest.raises(NotFoundError):
        record_run_results(db, other.ref, run.id, RunOutcome(solver_status=SolverStatus.UNKNOWN))


@pytest.mark.parametrize(
    "outcome",
    [
        RunOutcome(),
        RunOutcome(solver_status=SolverStatus.OPTIMAL),
        RunOutcome(solver_status=SolverStatus.UNKNOWN, failure_code=FailureCode.MODEL_INVALID),
    ],
)
def test_inconsistent_outcomes_are_programming_errors(
    db: Session, world: Any, outcome: RunOutcome
) -> None:
    setup_event(world)
    run = world.apply(start_run, request())

    with pytest.raises(ValueError):
        record_run_results(db, world.ref, run.id, outcome)
    db.refresh(run)
    assert run.status is RunStatus.RUNNING  # rolled back


def test_replan_results_respect_locks_against_the_baseline(db: Session, world: Any) -> None:
    setup = setup_event(world)
    plan = solved_plan(db, world, setup)
    world.apply(publish_plan, plan.id)
    world.apply(inputs.lock_table, setup["t1"].id)
    run = world.apply(start_run, request(RunMode.REPLAN))

    # Moving B off the locked table T1 violates the lock.
    result = record_run_results(
        db,
        world.ref,
        run.id,
        RunOutcome(
            solver_status=SolverStatus.OPTIMAL,
            plans=[
                candidate(
                    {setup["a"]: setup["t1"], setup["b"]: setup["t2"], setup["c"]: setup["t2"]}
                )
            ],
        ),
    )

    assert result.failure_code is FailureCode.VALIDATION_FAILED


# --- snapshots and excluded guests --------------------------------------------------------------


def test_constraints_involving_excluded_guests_are_ignored_and_reported(
    db: Session, world: Any
) -> None:
    setup = setup_event(world)
    invited = world.apply(inputs.create_guest, full_name="Maybe")  # INVITED: excluded by default
    pin = world.apply(inputs.pin_guest, invited.id, setup["t1"].id)
    keep = world.apply(inputs.add_keep_apart, setup["a"].id, invited.id)
    companion = world.apply(inputs.add_companion, setup["a"].id, invited.id)
    warmth = world.apply(inputs.add_warmth_sensitivity, setup["b"].id, 2)  # not a winter event

    run = world.apply(start_run, request())

    snapshot = db.get_one(InputSnapshot, run.input_snapshot_id)
    assert snapshot.snapshot["excluded_guest_ids"] == [str(invited.id)]
    assert {(i["item_id"], i["reason"]) for i in snapshot.ignored_items} == {
        (str(pin.id), GUEST_EXCLUDED),
        (str(keep.id), GUEST_EXCLUDED),
        (str(companion.id), GUEST_EXCLUDED),
        (str(warmth.id), NOT_WINTER_EVENT),
    }
    assert snapshot.snapshot["pins"] == snapshot.snapshot["keep_apart"] == []


def test_include_invited_option_includes_invited_guests(db: Session, world: Any) -> None:
    setup_event(world)
    world.apply(inputs.create_guest, full_name="Maybe")

    run = world.apply(start_run, request(include_invited=True))

    snapshot = db.get_one(InputSnapshot, run.input_snapshot_id)
    assert len(snapshot.snapshot["guests"]) == 4 and snapshot.include_invited


def test_snapshot_hash_is_stable_for_identical_inputs(db: Session, world: Any) -> None:
    setup_event(world)
    first = world.apply(start_run, request())
    second = world.apply(start_run, request())

    hashes = {db.get_one(InputSnapshot, r.input_snapshot_id).snapshot_hash for r in (first, second)}
    assert len(hashes) == 1


# --- manual plans -----------------------------------------------------------------------------


def test_manual_edit_creates_a_derived_plan_and_keeps_the_base(db: Session, world: Any) -> None:
    setup = setup_event(world)
    base = solved_plan(db, world, setup)
    base_before = plan_assignment_map(db, base.id)

    manual = world.apply(create_manual_plan, base.id, {setup["a"].id: setup["t2"].id})

    assert manual.source is PlanSource.MANUAL and manual.derived_from_plan_id == base.id
    assert manual.version_number == base.version_number + 1
    assert manual.solver_status is None and manual.optimization_run_id is None
    assert plan_assignment_map(db, base.id) == base_before
    placements = {
        a.guest_id: a.explanation["placement"]
        for a in db.execute(sa.select(Assignment).where(Assignment.plan_id == manual.id)).scalars()
    }
    assert placements == {
        setup["a"].id: "MANUAL",
        setup["b"].id: "CARRIED_FROM_BASE",
        setup["c"].id: "CARRIED_FROM_BASE",
    }


def test_invalid_manual_edit_is_rejected_and_stores_nothing(db: Session, world: Any) -> None:
    setup = setup_event(world)
    base = solved_plan(db, world, setup)
    plans, snapshots = count(db, SeatingPlan), count(db, InputSnapshot)

    with pytest.raises(DomainValidationError) as excinfo:
        create_manual_plan(db, world.ref, world.revision, base.id, {setup["c"].id: setup["t1"].id})

    assert [v["rule"] for v in excinfo.value.details["violations"]] == ["CAPACITY_EXCEEDED"]
    assert (count(db, SeatingPlan), count(db, InputSnapshot)) == (plans, snapshots)


def test_manual_edit_enforces_household_keep_apart_and_pins(db: Session, world: Any) -> None:
    setup = setup_event(world)
    base = solved_plan(db, world, setup)
    household = world.apply(inputs.create_household, name="AB", grouping_rule=GroupingRule.REQUIRED)
    world.apply(inputs.add_household_member, household.id, setup["a"].id)
    world.apply(inputs.add_household_member, household.id, setup["b"].id)
    world.apply(inputs.pin_guest, setup["c"].id, setup["t2"].id)

    with pytest.raises(DomainValidationError) as excinfo:
        create_manual_plan(
            db,
            world.ref,
            world.revision,
            base.id,
            {setup["a"].id: setup["t2"].id, setup["c"].id: setup["t1"].id},
        )

    rules = {v["rule"] for v in excinfo.value.details["violations"]}
    assert rules == {"HOUSEHOLD_SPLIT", "PIN"}


def test_manual_edit_of_a_locked_table_is_rejected(db: Session, world: Any) -> None:
    setup = setup_event(world)
    base = solved_plan(db, world, setup)
    world.apply(inputs.lock_table, setup["t2"].id)

    with pytest.raises(DomainValidationError) as excinfo:
        create_manual_plan(db, world.ref, world.revision, base.id, {setup["c"].id: setup["t1"].id})

    assert "LOCK" in {v["rule"] for v in excinfo.value.details["violations"]}


def test_manual_edit_drops_excluded_guests_and_requires_new_ones(db: Session, world: Any) -> None:
    setup = setup_event(world)
    base = solved_plan(db, world, setup)
    world.apply(
        inputs.update_guest_seating,
        setup["c"].id,
        attendance_status=AttendanceStatus.CANCELLED,
        requires_accessible_seating=False,
    )
    newcomer = world.apply(inputs.create_guest, full_name="D", attendance_status=CONFIRMED)

    with pytest.raises(DomainValidationError) as excinfo:
        create_manual_plan(db, world.ref, world.revision, base.id, {})
    assert excinfo.value.details["violations"][0]["rule"] == "UNSEATED_GUEST"

    manual = world.apply(create_manual_plan, base.id, {newcomer.id: setup["t2"].id})
    assert set(plan_assignment_map(db, manual.id)) == {
        str(setup["a"].id),
        str(setup["b"].id),
        str(newcomer.id),
    }
    assert not is_plan_stale(db, manual)


def test_manual_edit_cannot_use_other_events_or_excluded_guests(
    db: Session, world: Any, new_world: Any
) -> None:
    setup = setup_event(world)
    base = solved_plan(db, world, setup)
    other = new_world(db)
    theirs = setup_event(other)
    invited = world.apply(inputs.create_guest, full_name="Maybe")

    with pytest.raises(NotFoundError):
        create_manual_plan(db, world.ref, world.revision, base.id, {setup["a"].id: theirs["t1"].id})
    with pytest.raises(NotFoundError):
        create_manual_plan(db, other.ref, other.revision, base.id, {})
    with pytest.raises(DomainValidationError):
        create_manual_plan(db, world.ref, world.revision, base.id, {invited.id: setup["t2"].id})


def test_manual_edit_requires_expected_revision_and_open_event(db: Session, world: Any) -> None:
    setup = setup_event(world)
    base = solved_plan(db, world, setup)

    with pytest.raises(ConflictError):
        create_manual_plan(db, world.ref, world.revision - 1, base.id, {})
    world.apply(archive_event)
    with pytest.raises(ConflictError):
        create_manual_plan(db, world.ref, world.revision, base.id, {})


# --- publication ------------------------------------------------------------------------------


def test_publication_history_and_current_plan(db: Session, world: Any) -> None:
    setup = setup_event(world)
    first = solved_plan(db, world, setup)
    manual = world.apply(create_manual_plan, first.id, {setup["c"].id: setup["t2"].id})
    before = world.revision

    world.apply(publish_plan, first.id)
    world.apply(publish_plan, manual.id)

    current = current_publication(db, world.ref.event_id)
    assert current is not None and current.plan_id == manual.id
    assert [p.sequence_number for p in db.execute(sa.select(PlanPublication)).scalars()] == [1, 2]
    assert world.revision == before + 2
    assert current.published_by_organizer_id == world.ref.organizer_id


def test_publishing_a_stale_plan_requires_acknowledgement(db: Session, world: Any) -> None:
    setup = setup_event(world)
    plan = solved_plan(db, world, setup)
    world.apply(inputs.create_guest, full_name="Late", attendance_status=CONFIRMED)

    with pytest.raises(ConflictError) as excinfo:
        publish_plan(db, world.ref, world.revision, plan.id)
    assert excinfo.value.details == {"reason": "stale_plan"}
    assert count(db, PlanPublication) == 0

    publication = world.apply(publish_plan, plan.id, acknowledge_stale=True)
    assert publication.plan_was_stale is True


def test_cosmetic_changes_do_not_make_plans_stale(db: Session, world: Any) -> None:
    setup = setup_event(world)
    plan = solved_plan(db, world, setup)
    world.apply(inputs.rename_guest, setup["a"].id, full_name="Asha")

    publication = world.apply(publish_plan, plan.id)

    assert publication.plan_was_stale is False


def test_publish_rejects_stale_revision_archived_event_and_foreign_plan(
    db: Session, world: Any, new_world: Any
) -> None:
    setup = setup_event(world)
    plan = solved_plan(db, world, setup)
    other = new_world(db)

    with pytest.raises(ConflictError):
        publish_plan(db, world.ref, world.revision - 1, plan.id)
    with pytest.raises(NotFoundError):
        publish_plan(db, other.ref, other.revision, plan.id)
    with pytest.raises(NotFoundError):
        publish_plan(db, world.ref, world.revision, uuid.uuid4())
    world.apply(archive_event)
    with pytest.raises(ConflictError) as excinfo:
        publish_plan(db, world.ref, world.revision, plan.id)
    assert excinfo.value.details == {"reason": "archived"}
    assert count(db, PlanPublication) == 0


# --- immutability -----------------------------------------------------------------------------


def test_stored_plans_and_assignments_cannot_be_modified(db: Session, world: Any) -> None:
    setup = setup_event(world)
    plan = solved_plan(db, world, setup)

    plan.objective_value = 99.0
    with pytest.raises(ImmutableRecordError):
        db.flush()
    db.rollback()

    # Guest A sits at T1 in this plan; moving A is a real change.
    assignment = db.execute(
        sa.select(Assignment).where(
            Assignment.plan_id == plan.id, Assignment.guest_id == setup["a"].id
        )
    ).scalar_one()
    assert assignment.table_id == setup["t1"].id
    assignment.table_id = setup["t2"].id
    with pytest.raises(ImmutableRecordError):
        db.flush()
    db.rollback()


@pytest.mark.parametrize("model", [SeatingPlan, Assignment, InputSnapshot])
def test_history_cannot_be_deleted(db: Session, world: Any, model: type[Any]) -> None:
    setup = setup_event(world)
    solved_plan(db, world, setup)
    row = db.execute(sa.select(model)).scalars().first()

    db.delete(row)
    with pytest.raises(ImmutableRecordError):
        db.flush()
    db.rollback()


def test_finalized_run_cannot_be_modified(db: Session, world: Any) -> None:
    setup = setup_event(world)
    plan = solved_plan(db, world, setup)
    run = db.get_one(OptimizationRun, plan.optimization_run_id)

    run.status = RunStatus.RUNNING
    with pytest.raises(ImmutableRecordError):
        db.flush()
    db.rollback()


def test_running_run_may_change_only_outcome_columns(db: Session, world: Any) -> None:
    setup_event(world)
    run = world.apply(start_run, request())

    run.random_seed = 99
    with pytest.raises(ImmutableRecordError):
        db.flush()
    db.rollback()
