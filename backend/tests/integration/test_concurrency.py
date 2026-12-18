"""Concurrent mutations of one event (database design §7.2, §11, §12; V8, V12).

Two sessions on one SQLite file, the second in a thread. The first session
holds the event lock (an uncommitted guarded statement); the second blocks on
SQLite's write lock until the first commits, then must see the committed
state and be rejected, never silently overwrite it.
"""

import functools
import threading
import time
from collections.abc import Callable
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.exceptions import ConflictError
from app.models import PlanPublication, SeatingPlan
from app.models.enums import AttendanceStatus, RunMode, SolverStatus
from app.services import event_inputs as inputs
from app.services.events import guard_event, increment_revision, load_event, set_winter_event
from app.services.optimization_runs import (
    PlanCandidate,
    RunOutcome,
    RunRequest,
    record_run_results,
)
from app.services.optimization_runs import start_run as _start_run
from app.services.plans import publish_plan
from app.services.solver_limits import SolverLimits

HOLD_SECONDS = 0.3

# The provisional configured limits (D30), as the API layer will pass them.
LIMITS = SolverLimits.from_settings(Settings(_env_file=None))
start_run = functools.partial(_start_run, limits=LIMITS)


def run_in_thread(target: Callable[[], Any]) -> tuple[threading.Thread, dict[str, Any]]:
    outcome: dict[str, Any] = {}

    def wrapper() -> None:
        started = time.monotonic()
        try:
            outcome["result"] = target()
        except Exception as exc:
            outcome["error"] = exc
        outcome["waited"] = time.monotonic() - started

    thread = threading.Thread(target=wrapper)
    thread.start()
    return thread, outcome


def test_concurrent_writer_waits_and_is_rejected(
    db: Session, world: Any, session_factory: sessionmaker[Session]
) -> None:
    expected = world.revision

    # Session A: guard + increment, not yet committed (holds the lock).
    guard_event(db, world.ref, expected)
    increment_revision(db, world.ref, input_change=True, extra_values={"is_winter_event": True})

    with session_factory() as other:
        thread, outcome = run_in_thread(
            lambda: inputs.create_venue(other, world.ref, expected, name="Hall")
        )
        time.sleep(HOLD_SECONDS)
        assert thread.is_alive(), "the second writer must wait for the lock"
        db.commit()
        thread.join(timeout=10)

    assert outcome["waited"] >= HOLD_SECONDS
    error = outcome["error"]
    assert isinstance(error, ConflictError)
    assert error.details == {"reason": "revision_mismatch", "current_revision": expected + 1}
    event = load_event(db, world.ref)
    assert (event.revision, event.is_winter_event) == (expected + 1, True)


def test_sequential_writers_with_fresh_revisions_both_succeed(
    db: Session, world: Any, session_factory: sessionmaker[Session]
) -> None:
    set_winter_event(db, world.ref, world.revision, is_winter_event=True)

    with session_factory() as other:
        current = load_event(other, world.ref).revision
        other.commit()
        inputs.create_venue(other, world.ref, current, name="Hall")

    assert load_event(db, world.ref).revision == world.revision + 2


def test_input_change_racing_a_publication_makes_it_stale(
    db: Session, world: Any, session_factory: sessionmaker[Session]
) -> None:
    world.apply(inputs.create_venue, name="Hall")
    table = world.apply(inputs.create_table, label="T1", capacity=4)
    guest = world.apply(
        inputs.create_guest, full_name="A", attendance_status=AttendanceStatus.CONFIRMED
    )
    run = world.apply(
        start_run,
        RunRequest(
            mode=RunMode.INITIAL,
            objective_weights={},
            time_limit_seconds=1.0,
            random_seed=0,
            num_workers=1,
            solver_version="9.15",
        ),
    )
    record_run_results(
        db,
        world.ref,
        run.id,
        RunOutcome(
            solver_status=SolverStatus.OPTIMAL,
            plans=[PlanCandidate(SolverStatus.OPTIMAL, 0.0, {guest.id: table.id})],
        ),
    )
    world.refresh()
    plan_id = db.execute(sa.select(SeatingPlan.id)).scalar_one()
    db.commit()
    expected = world.revision

    # Session A changes an optimization input and holds the lock.
    guard_event(db, world.ref, expected)
    increment_revision(db, world.ref, input_change=True, extra_values={"is_winter_event": True})

    with session_factory() as other:
        # The client read revision `expected` before the input change and
        # publishes with it: it must not publish a now-stale plan silently.
        thread, outcome = run_in_thread(lambda: publish_plan(other, world.ref, expected, plan_id))
        time.sleep(HOLD_SECONDS)
        db.commit()
        thread.join(timeout=10)

    # Every input change also increments `revision`, so the racing publisher is
    # rejected by the revision check in the same atomic statement. (The stale
    # condition covers a client that uses the fresh revision with an old plan;
    # see test_publishing_a_stale_plan_requires_acknowledgement.)
    error = outcome["error"]
    assert isinstance(error, ConflictError)
    assert error.details["reason"] == "revision_mismatch"
    assert db.execute(sa.select(sa.func.count()).select_from(PlanPublication)).scalar_one() == 0


def test_failed_multi_step_transaction_leaves_nothing_behind(
    db: Session, world: Any, session_factory: sessionmaker[Session]
) -> None:
    world.apply(inputs.create_venue, name="Hall")
    world.apply(inputs.create_table, label="T1", capacity=4)
    before = load_event(db, world.ref)
    db.commit()

    # guard -> new table (pending) -> increment -> commit fails on the
    # duplicate label: every step must be rolled back, and another session
    # must be able to write immediately afterwards (no lock left behind).
    with pytest.raises(ConflictError):
        inputs.create_table(db, world.ref, world.revision, label="T1", capacity=2)

    with session_factory() as other:
        after = load_event(other, world.ref)
        assert (after.revision, after.input_revision) == (before.revision, before.input_revision)
        other.commit()
        inputs.create_table(other, world.ref, before.revision, label="T2", capacity=2)
