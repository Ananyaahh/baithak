"""Organizer-scoped plan reads and publication lookups at the service layer (P3.4)."""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import NotFoundError
from app.models import SeatingPlan
from app.models.enums import AttendanceStatus, RunMode
from app.services import event_inputs as inputs
from app.services.events import EventRef
from app.services.optimization_runs import RunRequest
from app.services.plans import (
    get_current_publication,
    get_plan,
    plan_details,
    publish_plan,
)
from app.services.run_execution import execute_run
from app.services.solver_limits import SolverLimits, SolveSlots

LIMITS = SolverLimits.from_settings(Settings(_env_file=None))


def solved_plan(world: Any) -> SeatingPlan:
    world.apply(inputs.create_venue, name="Hall")
    world.apply(inputs.create_table, label="T1", capacity=4)
    for name in ("A", "B"):
        world.apply(
            inputs.create_guest, full_name=name, attendance_status=AttendanceStatus.CONFIRMED
        )
    run = world.apply(
        execute_run,
        RunRequest(mode=RunMode.INITIAL, objective_weights={}, random_seed=1, solver_version="x"),
        limits=LIMITS,
        slots=SolveSlots(LIMITS),
    )
    [plan] = run.plans
    return plan  # type: ignore[no-any-return]


def foreign(world: Any) -> EventRef:
    """The world's event, as seen by an organizer who does not own it."""
    return EventRef(organizer_id=uuid.uuid4(), event_id=world.ref.event_id)


def test_get_plan_is_organizer_scoped(db: Session, world: Any) -> None:
    plan = solved_plan(world)

    assert get_plan(db, world.ref, plan.id).id == plan.id
    with pytest.raises(NotFoundError, match="Event not found"):
        get_plan(db, foreign(world), plan.id)


def test_get_current_publication_is_organizer_scoped(db: Session, world: Any) -> None:
    plan = solved_plan(world)
    assert get_current_publication(db, world.ref) is None

    publication = world.apply(publish_plan, plan.id)

    assert get_current_publication(db, world.ref).id == publication.id  # type: ignore[union-attr]
    with pytest.raises(NotFoundError, match="Event not found"):
        get_current_publication(db, foreign(world))


def test_plan_details_are_sorted_and_flag_the_current_publication(db: Session, world: Any) -> None:
    plan = solved_plan(world)

    before = plan_details(db, plan)
    world.apply(publish_plan, plan.id)
    after = plan_details(db, plan)

    guest_keys = [str(a.guest_id) for a in before.assignments]
    assert guest_keys == sorted(guest_keys) and len(guest_keys) == 2
    metric_keys = [m.metric_key for m in before.metrics]
    assert metric_keys == sorted(metric_keys)
    assert (before.is_current_publication, after.is_current_publication) == (False, True)
    assert before.is_stale is False and before.input_revision == after.input_revision


def test_publish_answers_a_foreign_event_like_a_missing_one(
    db: Session, world: Any, new_world: Callable[..., Any]
) -> None:
    plan = solved_plan(world)
    revision = world.revision

    with pytest.raises(NotFoundError) as foreign_error:
        publish_plan(db, foreign(world), revision, plan.id)
    with pytest.raises(NotFoundError) as missing_error:
        publish_plan(db, EventRef(world.ref.organizer_id, uuid.uuid4()), revision, plan.id)

    assert foreign_error.value.message == missing_error.value.message == "Event not found."
