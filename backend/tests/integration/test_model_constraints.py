"""Behaviour of the domain schema: relationships, isolation, uniqueness, CHECKs,
delete rules and timestamps.

Every test runs on its own copy of a database created by the real Alembic
migration, through the application engine (SQLite foreign keys on).
"""

import io
import shutil
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session

from app.db.session import build_engine, build_session_factory
from app.models import (
    Assignment,
    Event,
    GamificationAchievement,
    Guest,
    GuestPreference,
    Household,
    HouseholdMember,
    InputSnapshot,
    OptimizationRun,
    OptimizationRunBaseline,
    Organizer,
    PlanMetric,
    PlanPublication,
    SeatingConstraint,
    SeatingPlan,
    Venue,
    VenueTable,
    Zone,
)
from app.models.enums import (
    AchievementScope,
    AttendanceStatus,
    ConstraintType,
    FailureCode,
    GroupingRule,
    PlanSource,
    PreferenceType,
    RunMode,
    RunStatus,
    SolverStatus,
    StabilityMode,
)
from app.models.types import NaiveDatetimeError

BACKEND_DIR = Path(__file__).resolve().parents[2]


# --- fixtures -----------------------------------------------------------------


@pytest.fixture(scope="module")
def template_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("template") / "template.db"
    config = Config(str(BACKEND_DIR / "alembic.ini"), stdout=io.StringIO())
    config.attributes["configure_logger"] = False
    config.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(config, "head")
    return path


@pytest.fixture
def session(template_db: Path, tmp_path: Path) -> Iterator[Session]:
    path = tmp_path / "test.db"
    shutil.copy(template_db, path)
    engine = build_engine(f"sqlite:///{path}")
    with build_session_factory(engine)() as db_session:
        yield db_session
    engine.dispose()


class Factory:
    """Creates valid rows and flushes each one, so failures are isolated."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def add[T](self, obj: T) -> T:
        self.session.add(obj)
        self.session.flush()
        return obj

    def organizer(self) -> Organizer:
        return self.add(Organizer(display_name="Organizer"))

    def event(self, organizer: Organizer | None = None, **kw: Any) -> Event:
        organizer = organizer or self.organizer()
        return self.add(Event(organizer_id=organizer.id, name="Wedding", **kw))

    def venue(self, event: Event) -> Venue:
        return self.add(Venue(event_id=event.id, name="Hall"))

    def zone(self, venue: Venue, name: str = "Garden") -> Zone:
        return self.add(Zone(event_id=venue.event_id, venue_id=venue.id, name=name))

    def table(
        self, venue: Venue, label: str = "T1", zone: Zone | None = None, **kw: Any
    ) -> VenueTable:
        kw.setdefault("capacity", 8)
        return self.add(
            VenueTable(
                event_id=venue.event_id,
                venue_id=venue.id,
                zone_id=zone.id if zone else None,
                label=label,
                **kw,
            )
        )

    def guest(self, event: Event, name: str = "Guest", **kw: Any) -> Guest:
        return self.add(Guest(event_id=event.id, full_name=name, **kw))

    def household(self, event: Event, **kw: Any) -> Household:
        return self.add(Household(event_id=event.id, name="Sharma", **kw))

    def member(self, household: Household, guest: Guest) -> HouseholdMember:
        return self.add(
            HouseholdMember(
                event_id=household.event_id, household_id=household.id, guest_id=guest.id
            )
        )

    def snapshot(self, event: Event) -> InputSnapshot:
        return self.add(
            InputSnapshot(
                event_id=event.id,
                input_revision=event.input_revision,
                include_invited=False,
                format_version=1,
                snapshot={},
                snapshot_hash="0" * 64,
                ignored_items=[],
            )
        )

    def run(
        self, event: Event, snapshot: InputSnapshot | None = None, **kw: Any
    ) -> OptimizationRun:
        snapshot = snapshot or self.snapshot(event)
        values: dict[str, Any] = {
            "mode": RunMode.INITIAL,
            "requested_alternatives": 3,
            "objective_weights": {},
            "time_limit_seconds": 5.0,
            "random_seed": 0,
            "num_workers": 1,
            "solver_version": "9.15",
        }
        values.update(kw)
        return self.add(OptimizationRun(event_id=event.id, input_snapshot_id=snapshot.id, **values))

    def solver_plan(self, run: OptimizationRun, version: int, rank: int = 1) -> SeatingPlan:
        return self.add(
            SeatingPlan(
                event_id=run.event_id,
                source=PlanSource.SOLVER,
                input_snapshot_id=run.input_snapshot_id,
                optimization_run_id=run.id,
                version_number=version,
                alternative_rank=rank,
                solver_status=SolverStatus.OPTIMAL,
                objective_value=0.0,
            )
        )

    def manual_plan(self, base: SeatingPlan, version: int) -> SeatingPlan:
        return self.add(
            SeatingPlan(
                event_id=base.event_id,
                source=PlanSource.MANUAL,
                input_snapshot_id=base.input_snapshot_id,
                derived_from_plan_id=base.id,
                version_number=version,
            )
        )

    def assignment(self, plan: SeatingPlan, guest: Guest, table: VenueTable) -> Assignment:
        return self.add(
            Assignment(
                event_id=plan.event_id,
                plan_id=plan.id,
                guest_id=guest.id,
                table_id=table.id,
                explanation={"placement": "SOLVER"},
            )
        )


@pytest.fixture
def make(session: Session) -> Factory:
    return Factory(session)


def assert_rejected(session: Session, obj: Any) -> None:
    session.add(obj)
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def count(session: Session, model: type[Any]) -> int:
    return session.execute(sa.select(sa.func.count()).select_from(model)).scalar_one()


# --- defaults, timestamps, relationships ---------------------------------------


def test_defaults(make: Factory) -> None:
    event = make.event()
    venue = make.venue(event)
    table = make.table(venue)
    guest = make.guest(event)
    household = make.household(event)

    assert (event.revision, event.input_revision) == (1, 1)
    assert event.is_winter_event is False
    assert event.challenges_enabled is False
    assert event.archived_at is None
    assert guest.attendance_status is AttendanceStatus.INVITED
    assert guest.requires_accessible_seating is False
    assert household.grouping_rule is GroupingRule.NONE
    assert (table.warmth_level, table.is_active, table.is_accessible) == (0, True, False)


def test_timestamps_are_aware_utc_after_reload(session: Session, make: Factory) -> None:
    event = make.event()
    session.commit()
    session.expire_all()

    reloaded = session.get(Event, event.id)

    assert reloaded is not None
    assert reloaded.created_at.tzinfo is UTC
    assert reloaded.updated_at.tzinfo is UTC


def test_non_utc_datetime_is_stored_as_the_same_instant(session: Session, make: Factory) -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    starts = datetime(2027, 1, 15, 19, 0, tzinfo=ist)
    event = make.event(starts_at=starts)
    session.commit()
    session.expire_all()

    reloaded = session.get(Event, event.id)

    assert reloaded is not None and reloaded.starts_at is not None
    assert reloaded.starts_at == starts
    assert reloaded.starts_at.tzinfo is UTC


def test_naive_datetime_is_rejected(session: Session, make: Factory) -> None:
    event = make.event()
    event.archived_at = datetime(2027, 1, 1, 12, 0)

    with pytest.raises(StatementError) as excinfo:
        session.flush()
    assert isinstance(excinfo.value.orig, NaiveDatetimeError)
    session.rollback()


def test_event_side_relationships(session: Session, make: Factory) -> None:
    organizer = make.organizer()
    event = make.event(organizer)
    venue = make.venue(event)
    zone = make.zone(venue)
    table = make.table(venue, zone=zone)
    guest = make.guest(event, "Asha")
    friend = make.guest(event, "Ravi")
    household = make.household(event)
    make.member(household, guest)
    make.add(
        GuestPreference(
            event_id=event.id,
            guest_id=guest.id,
            preference_type=PreferenceType.COMPANION,
            companion_guest_id=friend.id,
        )
    )
    session.commit()
    session.expire_all()

    loaded = session.get(Organizer, organizer.id)
    assert loaded is not None
    [loaded_event] = loaded.events
    assert loaded_event.venue is not None
    assert [z.name for z in loaded_event.venue.zones] == ["Garden"]
    assert [t.id for t in loaded_event.venue.tables] == [table.id]
    assert [t.id for t in loaded_event.venue.zones[0].tables] == [table.id]
    assert {g.full_name for g in loaded_event.guests} == {"Asha", "Ravi"}
    [loaded_household] = loaded_event.households
    assert [m.guest.full_name for m in loaded_household.members] == ["Asha"]
    asha = next(g for g in loaded_event.guests if g.full_name == "Asha")
    assert asha.household_membership is not None
    assert asha.household_membership.household.id == household.id
    [preference] = asha.preferences
    assert preference.companion is not None and preference.companion.full_name == "Ravi"


def test_plan_side_relationships(session: Session, make: Factory) -> None:
    event = make.event()
    venue = make.venue(event)
    table = make.table(venue)
    guest = make.guest(event)
    run = make.run(event)
    second = make.solver_plan(run, version=2, rank=2)
    first = make.solver_plan(run, version=1, rank=1)
    make.assignment(first, guest, table)
    make.add(PlanMetric(event_id=event.id, plan_id=first.id, metric_key="kept", value=1.0))
    manual = make.manual_plan(first, version=3)
    replan = make.run(event, mode=RunMode.REPLAN, stability_mode=StabilityMode.SOFT)
    make.add(
        OptimizationRunBaseline(
            event_id=event.id, optimization_run_id=replan.id, baseline_plan_id=manual.id
        )
    )
    session.commit()
    session.expire_all()

    loaded_run = session.get(OptimizationRun, run.id)
    assert loaded_run is not None
    assert [p.id for p in loaded_run.plans] == [first.id, second.id]  # ordered by rank
    assert loaded_run.input_snapshot.id == run.input_snapshot_id
    loaded_first = loaded_run.plans[0]
    assert [(a.guest.id, a.table.id) for a in loaded_first.assignments] == [(guest.id, table.id)]
    assert [m.metric_key for m in loaded_first.metrics] == ["kept"]
    loaded_manual = session.get(SeatingPlan, manual.id)
    assert loaded_manual is not None and loaded_manual.derived_from is not None
    assert loaded_manual.derived_from.id == first.id
    loaded_replan = session.get(OptimizationRun, replan.id)
    assert loaded_replan is not None and loaded_replan.baseline is not None
    assert loaded_replan.baseline.baseline_plan.id == manual.id


# --- cross-event isolation (design §5) -------------------------------------------


def test_household_member_from_another_event_is_rejected(session: Session, make: Factory) -> None:
    household = make.household(make.event())
    stranger = make.guest(make.event())

    assert_rejected(
        session,
        HouseholdMember(
            event_id=household.event_id, household_id=household.id, guest_id=stranger.id
        ),
    )


def test_assignment_to_another_events_table_is_rejected(session: Session, make: Factory) -> None:
    event = make.event()
    plan = make.solver_plan(make.run(event), version=1)
    guest = make.guest(event)
    foreign_table = make.table(make.venue(make.event()))

    assert_rejected(
        session,
        Assignment(
            event_id=event.id,
            plan_id=plan.id,
            guest_id=guest.id,
            table_id=foreign_table.id,
            explanation={},
        ),
    )


def test_table_in_another_events_zone_is_rejected(session: Session, make: Factory) -> None:
    venue = make.venue(make.event())
    foreign_zone = make.zone(make.venue(make.event()))

    assert_rejected(
        session,
        VenueTable(
            event_id=venue.event_id,
            venue_id=venue.id,
            zone_id=foreign_zone.id,
            label="X",
            capacity=4,
        ),
    )


def test_event_challenge_must_belong_to_the_events_organizer(
    session: Session, make: Factory
) -> None:
    event = make.event()
    other_organizer = make.organizer()

    assert_rejected(
        session,
        GamificationAchievement(
            organizer_id=other_organizer.id,
            event_id=event.id,
            scope=AchievementScope.EVENT_CHALLENGE,
            achievement_key="first_publish",
            catalogue_version=1,
        ),
    )


# --- uniqueness -----------------------------------------------------------------


def test_one_venue_per_event(session: Session, make: Factory) -> None:
    event = make.event()
    make.venue(event)

    assert_rejected(session, Venue(event_id=event.id, name="Second hall"))


def test_guest_belongs_to_at_most_one_household(session: Session, make: Factory) -> None:
    event = make.event()
    guest = make.guest(event)
    make.member(make.household(event), guest)
    second = make.household(event)

    assert_rejected(
        session, HouseholdMember(event_id=event.id, household_id=second.id, guest_id=guest.id)
    )


def test_zone_names_and_table_labels_are_unique_per_venue(session: Session, make: Factory) -> None:
    venue = make.venue(make.event())
    make.zone(venue, "Garden")
    make.table(venue, "T1")

    assert_rejected(session, Zone(event_id=venue.event_id, venue_id=venue.id, name="Garden"))
    venue = make.venue(make.event())
    make.table(venue, "T1")
    assert_rejected(
        session, VenueTable(event_id=venue.event_id, venue_id=venue.id, label="T1", capacity=2)
    )


def test_guest_is_assigned_at_most_once_per_plan(session: Session, make: Factory) -> None:
    event = make.event()
    venue = make.venue(event)
    t1, t2 = make.table(venue, "T1"), make.table(venue, "T2")
    guest = make.guest(event)
    plan = make.solver_plan(make.run(event), version=1)
    make.assignment(plan, guest, t1)

    assert_rejected(
        session,
        Assignment(
            event_id=event.id, plan_id=plan.id, guest_id=guest.id, table_id=t2.id, explanation={}
        ),
    )


def test_plan_versions_are_unique_per_event(session: Session, make: Factory) -> None:
    event = make.event()
    make.solver_plan(make.run(event), version=1)
    run = make.run(event)

    assert_rejected(
        session,
        SeatingPlan(
            event_id=event.id,
            source=PlanSource.SOLVER,
            input_snapshot_id=run.input_snapshot_id,
            optimization_run_id=run.id,
            version_number=1,
            alternative_rank=1,
            solver_status=SolverStatus.FEASIBLE,
            objective_value=1.0,
        ),
    )


def test_alternative_ranks_are_unique_per_run(session: Session, make: Factory) -> None:
    run = make.run(make.event())
    make.solver_plan(run, version=1, rank=1)

    assert_rejected(
        session,
        SeatingPlan(
            event_id=run.event_id,
            source=PlanSource.SOLVER,
            input_snapshot_id=run.input_snapshot_id,
            optimization_run_id=run.id,
            version_number=2,
            alternative_rank=1,
            solver_status=SolverStatus.FEASIBLE,
            objective_value=1.0,
        ),
    )


def test_publication_sequence_is_unique_per_event(session: Session, make: Factory) -> None:
    event = make.event()
    plan = make.solver_plan(make.run(event), version=1)

    def publication(sequence: int) -> PlanPublication:
        return PlanPublication(
            event_id=event.id,
            plan_id=plan.id,
            sequence_number=sequence,
            event_revision=2,
            event_input_revision=1,
            plan_was_stale=False,
        )

    make.add(publication(1))
    assert_rejected(session, publication(1))


def test_one_run_baseline_per_run(session: Session, make: Factory) -> None:
    event = make.event()
    plan = make.solver_plan(make.run(event), version=1)
    replan = make.run(event, mode=RunMode.REPLAN, stability_mode=StabilityMode.SOFT)
    make.add(
        OptimizationRunBaseline(
            event_id=event.id, optimization_run_id=replan.id, baseline_plan_id=plan.id
        )
    )

    assert_rejected(
        session,
        OptimizationRunBaseline(
            event_id=event.id, optimization_run_id=replan.id, baseline_plan_id=plan.id
        ),
    )


# --- CHECK constraints ----------------------------------------------------------


@pytest.mark.parametrize(("capacity", "ok"), [(0, False), (-1, False), (1, True)])
def test_table_capacity_must_be_positive(
    session: Session, make: Factory, capacity: int, ok: bool
) -> None:
    venue = make.venue(make.event())
    table = VenueTable(event_id=venue.event_id, venue_id=venue.id, label="T", capacity=capacity)
    if ok:
        make.add(table)
    else:
        assert_rejected(session, table)


@pytest.mark.parametrize(("warmth", "ok"), [(-1, False), (0, True), (3, True), (4, False)])
def test_table_warmth_is_zero_to_three(
    session: Session, make: Factory, warmth: int, ok: bool
) -> None:
    venue = make.venue(make.event())
    table = VenueTable(
        event_id=venue.event_id, venue_id=venue.id, label="T", capacity=4, warmth_level=warmth
    )
    if ok:
        make.add(table)
    else:
        assert_rejected(session, table)


def test_input_revision_cannot_exceed_revision(session: Session, make: Factory) -> None:
    organizer = make.organizer()

    assert_rejected(
        session, Event(organizer_id=organizer.id, name="E", revision=2, input_revision=3)
    )


def test_revision_must_be_positive(session: Session, make: Factory) -> None:
    organizer = make.organizer()

    assert_rejected(
        session, Event(organizer_id=organizer.id, name="E", revision=0, input_revision=0)
    )


def test_enum_check_rejects_unknown_values_at_database_level(
    session: Session, make: Factory
) -> None:
    event = make.event()
    now = datetime.now(UTC).isoformat()

    with pytest.raises(IntegrityError):
        session.execute(
            sa.text(
                "INSERT INTO guests (id, event_id, full_name, attendance_status,"
                " requires_accessible_seating, created_at, updated_at)"
                " VALUES (:id, :event_id, 'X', 'MAYBE', 0, :now, :now)"
            ),
            {"id": uuid.uuid4().hex, "event_id": event.id.hex, "now": now},
        )
    session.rollback()


# preferences


def _preference(guest: Guest, **kw: Any) -> GuestPreference:
    return GuestPreference(event_id=guest.event_id, guest_id=guest.id, **kw)


def test_preference_shape_is_enforced(session: Session, make: Factory) -> None:
    event = make.event()
    guest = make.guest(event)
    zone = make.zone(make.venue(event))

    assert_rejected(session, _preference(guest, preference_type=PreferenceType.PREFERRED_ZONE))
    # The rollback discarded the rows above; start from a fresh event.
    event = make.event()
    guest = make.guest(event)
    zone = make.zone(make.venue(event))
    assert_rejected(
        session,
        _preference(
            guest,
            preference_type=PreferenceType.WARMTH_SENSITIVITY,
            warmth_sensitivity=2,
            zone_id=zone.id,
        ),
    )


def test_companion_cannot_be_self(session: Session, make: Factory) -> None:
    guest = make.guest(make.event())

    assert_rejected(
        session,
        _preference(guest, preference_type=PreferenceType.COMPANION, companion_guest_id=guest.id),
    )


@pytest.mark.parametrize(("sensitivity", "ok"), [(0, False), (1, True), (3, True), (4, False)])
def test_warmth_sensitivity_range(
    session: Session, make: Factory, sensitivity: int, ok: bool
) -> None:
    guest = make.guest(make.event())
    preference = _preference(
        guest, preference_type=PreferenceType.WARMTH_SENSITIVITY, warmth_sensitivity=sensitivity
    )
    if ok:
        make.add(preference)
    else:
        assert_rejected(session, preference)


def test_one_preferred_zone_and_one_warmth_per_guest(session: Session, make: Factory) -> None:
    event = make.event()
    venue = make.venue(event)
    garden, hall = make.zone(venue, "Garden"), make.zone(venue, "Hall")
    guest = make.guest(event)
    make.add(_preference(guest, preference_type=PreferenceType.PREFERRED_ZONE, zone_id=garden.id))
    make.add(
        _preference(guest, preference_type=PreferenceType.WARMTH_SENSITIVITY, warmth_sensitivity=2)
    )

    assert_rejected(
        session, _preference(guest, preference_type=PreferenceType.PREFERRED_ZONE, zone_id=hall.id)
    )


def test_several_companions_but_no_duplicate_pair(session: Session, make: Factory) -> None:
    event = make.event()
    guest, a, b = make.guest(event), make.guest(event), make.guest(event)
    make.add(_preference(guest, preference_type=PreferenceType.COMPANION, companion_guest_id=a.id))
    make.add(_preference(guest, preference_type=PreferenceType.COMPANION, companion_guest_id=b.id))

    assert_rejected(
        session,
        _preference(guest, preference_type=PreferenceType.COMPANION, companion_guest_id=a.id),
    )


# hard constraints


def _constraint(event: Event, **kw: Any) -> SeatingConstraint:
    return SeatingConstraint(event_id=event.id, **kw)


def test_keep_apart_requires_canonical_order_and_is_unique(session: Session, make: Factory) -> None:
    event = make.event()
    low, high = sorted([make.guest(event).id, make.guest(event).id])

    assert_rejected(
        session,
        _constraint(
            event, constraint_type=ConstraintType.KEEP_APART, guest_id=high, other_guest_id=low
        ),
    )
    event = make.event()
    low, high = sorted([make.guest(event).id, make.guest(event).id])
    make.add(
        _constraint(
            event, constraint_type=ConstraintType.KEEP_APART, guest_id=low, other_guest_id=high
        )
    )
    assert_rejected(
        session,
        _constraint(
            event, constraint_type=ConstraintType.KEEP_APART, guest_id=low, other_guest_id=high
        ),
    )


def test_constraint_shape_is_enforced(session: Session, make: Factory) -> None:
    event = make.event()
    guest = make.guest(event)

    assert_rejected(
        session, _constraint(event, constraint_type=ConstraintType.PIN_TO_TABLE, guest_id=guest.id)
    )


def test_one_pin_per_guest_and_one_lock_per_table(session: Session, make: Factory) -> None:
    event = make.event()
    venue = make.venue(event)
    t1, t2 = make.table(venue, "T1"), make.table(venue, "T2")
    guest = make.guest(event)
    make.add(
        _constraint(
            event, constraint_type=ConstraintType.PIN_TO_TABLE, guest_id=guest.id, table_id=t1.id
        )
    )
    # A lock on the same table must coexist with the pin: two indexes on
    # table_id no longer collide (review finding #1).
    make.add(_constraint(event, constraint_type=ConstraintType.LOCK_TABLE, table_id=t1.id))

    assert_rejected(
        session,
        _constraint(
            event, constraint_type=ConstraintType.PIN_TO_TABLE, guest_id=guest.id, table_id=t2.id
        ),
    )
    event = make.event()
    table = make.table(make.venue(event))
    make.add(_constraint(event, constraint_type=ConstraintType.LOCK_TABLE, table_id=table.id))
    assert_rejected(
        session, _constraint(event, constraint_type=ConstraintType.LOCK_TABLE, table_id=table.id)
    )


# runs


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"mode": RunMode.REPLAN}, id="replan-without-stability"),
        pytest.param({"stability_mode": StabilityMode.SOFT}, id="initial-with-stability"),
        pytest.param({"max_moves": 3}, id="max-moves-without-stability-null-trap"),
        pytest.param(
            {"mode": RunMode.REPLAN, "stability_mode": StabilityMode.SOFT, "max_moves": 3},
            id="max-moves-with-soft",
        ),
        pytest.param(
            {"mode": RunMode.REPLAN, "stability_mode": StabilityMode.MAX_MOVES},
            id="max-moves-mode-without-value",
        ),
        pytest.param(
            {"mode": RunMode.REPLAN, "stability_mode": StabilityMode.MAX_MOVES, "max_moves": -1},
            id="negative-max-moves",
        ),
        pytest.param({"requested_alternatives": 4}, id="four-alternatives"),
        pytest.param({"requested_alternatives": 0}, id="zero-alternatives"),
        pytest.param({"time_limit_seconds": 0.0}, id="zero-time-limit"),
        pytest.param({"num_workers": 0}, id="zero-workers"),
        pytest.param({"solver_status": SolverStatus.OPTIMAL}, id="running-with-solver-status"),
        pytest.param(
            {"status": RunStatus.SUCCEEDED, "solver_status": SolverStatus.OPTIMAL},
            id="succeeded-unfinished",
        ),
        pytest.param(
            {"status": RunStatus.FAILED, "finished_at": datetime.now(UTC)}, id="failed-without-code"
        ),
        pytest.param(
            {
                "status": RunStatus.FAILED,
                "finished_at": datetime.now(UTC),
                "failure_code": FailureCode.MODEL_INVALID,
                "solver_status": SolverStatus.UNKNOWN,
            },
            id="failed-with-solver-status",
        ),
    ],
)
def test_invalid_runs_are_rejected(
    session: Session, make: Factory, overrides: dict[str, Any]
) -> None:
    event = make.event()
    snapshot = make.snapshot(event)
    values: dict[str, Any] = {
        "mode": RunMode.INITIAL,
        "requested_alternatives": 1,
        "objective_weights": {},
        "time_limit_seconds": 1.0,
        "random_seed": 0,
        "num_workers": 1,
        "solver_version": "9.15",
    }
    values.update(overrides)

    assert_rejected(
        session, OptimizationRun(event_id=event.id, input_snapshot_id=snapshot.id, **values)
    )


def test_valid_run_lifecycle_values_are_accepted(make: Factory) -> None:
    event = make.event()
    make.run(event, mode=RunMode.REPLAN, stability_mode=StabilityMode.MAX_MOVES, max_moves=0)
    make.run(
        event,
        status=RunStatus.SUCCEEDED,
        solver_status=SolverStatus.INFEASIBLE,
        finished_at=datetime.now(UTC),
        diagnosis={"conflicts": []},
    )
    make.run(
        event,
        status=RunStatus.FAILED,
        failure_code=FailureCode.ABANDONED,
        finished_at=datetime.now(UTC),
    )


# plans


def test_solver_plan_requires_its_run_fields(session: Session, make: Factory) -> None:
    run = make.run(make.event())

    assert_rejected(
        session,
        SeatingPlan(
            event_id=run.event_id,
            source=PlanSource.SOLVER,
            input_snapshot_id=run.input_snapshot_id,
            version_number=1,
        ),
    )


def test_manual_plan_requires_a_base_and_no_solver_fields(session: Session, make: Factory) -> None:
    run = make.run(make.event())
    base = make.solver_plan(run, version=1)

    assert_rejected(
        session,
        SeatingPlan(
            event_id=run.event_id,
            source=PlanSource.MANUAL,
            input_snapshot_id=run.input_snapshot_id,
            version_number=2,
        ),
    )
    run = make.run(make.event())
    base = make.solver_plan(run, version=1)
    assert_rejected(
        session,
        SeatingPlan(
            event_id=run.event_id,
            source=PlanSource.MANUAL,
            input_snapshot_id=run.input_snapshot_id,
            derived_from_plan_id=base.id,
            version_number=2,
            solver_status=SolverStatus.FEASIBLE,
        ),
    )


@pytest.mark.parametrize("status", [SolverStatus.INFEASIBLE, SolverStatus.UNKNOWN])
def test_stored_plans_are_only_optimal_or_feasible(
    session: Session, make: Factory, status: SolverStatus
) -> None:
    run = make.run(make.event())

    assert_rejected(
        session,
        SeatingPlan(
            event_id=run.event_id,
            source=PlanSource.SOLVER,
            input_snapshot_id=run.input_snapshot_id,
            optimization_run_id=run.id,
            version_number=1,
            alternative_rank=1,
            solver_status=status,
            objective_value=0.0,
        ),
    )


def test_alternative_rank_is_one_to_three(session: Session, make: Factory) -> None:
    run = make.run(make.event())

    assert_rejected(
        session,
        SeatingPlan(
            event_id=run.event_id,
            source=PlanSource.SOLVER,
            input_snapshot_id=run.input_snapshot_id,
            optimization_run_id=run.id,
            version_number=1,
            alternative_rank=4,
            solver_status=SolverStatus.OPTIMAL,
            objective_value=0.0,
        ),
    )


# achievements


def test_achievement_scope_matches_event(session: Session, make: Factory) -> None:
    event = make.event()

    def achievement(scope: AchievementScope, event_id: uuid.UUID | None) -> GamificationAchievement:
        return GamificationAchievement(
            organizer_id=event.organizer_id,
            event_id=event_id,
            scope=scope,
            achievement_key="k",
            catalogue_version=1,
        )

    assert_rejected(session, achievement(AchievementScope.PERSONAL, event.id))
    event = make.event()
    assert_rejected(
        session,
        GamificationAchievement(
            organizer_id=event.organizer_id,
            scope=AchievementScope.EVENT_CHALLENGE,
            achievement_key="k",
            catalogue_version=1,
        ),
    )


def test_achievements_are_awarded_once_per_scope(session: Session, make: Factory) -> None:
    event = make.event()

    def achievement(event_id: uuid.UUID | None) -> GamificationAchievement:
        scope = AchievementScope.EVENT_CHALLENGE if event_id else AchievementScope.PERSONAL
        return GamificationAchievement(
            organizer_id=event.organizer_id,
            event_id=event_id,
            scope=scope,
            achievement_key="first_publish",
            catalogue_version=1,
        )

    make.add(achievement(None))
    make.add(achievement(event.id))  # same key, other scope: allowed

    assert_rejected(session, achievement(None))
    event = make.event()
    make.add(achievement(event.id))
    assert_rejected(session, achievement(event.id))


# --- delete behaviour (design §4.5, §13) ----------------------------------------------


def test_deleting_a_guest_cascades_to_its_inputs(session: Session, make: Factory) -> None:
    event = make.event()
    table = make.table(make.venue(event))
    guest, other = make.guest(event), make.guest(event)
    make.member(make.household(event), guest)
    make.add(
        _preference(guest, preference_type=PreferenceType.COMPANION, companion_guest_id=other.id)
    )
    make.add(
        _preference(other, preference_type=PreferenceType.COMPANION, companion_guest_id=guest.id)
    )
    low, high = sorted([guest.id, other.id])
    make.add(
        _constraint(
            event, constraint_type=ConstraintType.KEEP_APART, guest_id=low, other_guest_id=high
        )
    )
    make.add(
        _constraint(
            event, constraint_type=ConstraintType.PIN_TO_TABLE, guest_id=guest.id, table_id=table.id
        )
    )

    session.delete(guest)
    session.flush()

    assert count(session, HouseholdMember) == 0
    assert count(session, GuestPreference) == 0
    assert count(session, SeatingConstraint) == 0
    assert count(session, Guest) == 1


def test_assigned_guest_cannot_be_deleted(session: Session, make: Factory) -> None:
    event = make.event()
    guest = make.guest(event)
    make.assignment(
        make.solver_plan(make.run(event), version=1), guest, make.table(make.venue(event))
    )

    session.delete(guest)
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_pinned_table_cannot_be_deleted(session: Session, make: Factory) -> None:
    event = make.event()
    table = make.table(make.venue(event))
    make.add(
        _constraint(
            event,
            constraint_type=ConstraintType.PIN_TO_TABLE,
            guest_id=make.guest(event).id,
            table_id=table.id,
        )
    )

    session.delete(table)
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_zone_with_tables_cannot_be_deleted(session: Session, make: Factory) -> None:
    venue = make.venue(make.event())
    zone = make.zone(venue)
    make.table(venue, zone=zone)

    session.delete(zone)
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_deleting_a_household_keeps_its_guests(session: Session, make: Factory) -> None:
    event = make.event()
    household = make.household(event)
    make.member(household, make.guest(event))

    session.delete(household)
    session.flush()

    assert count(session, HouseholdMember) == 0
    assert count(session, Guest) == 1


def test_plans_and_their_history_cannot_be_deleted_while_referenced(
    session: Session, make: Factory
) -> None:
    # The ORM refuses to delete plans (app.models.immutability); the database
    # RESTRICT is the second line of defence, checked here with Core SQL.
    event = make.event()
    plan = make.solver_plan(make.run(event), version=1)
    make.assignment(plan, make.guest(event), make.table(make.venue(event)))

    with pytest.raises(IntegrityError):
        session.execute(sa.delete(SeatingPlan).where(SeatingPlan.id == plan.id))
    session.rollback()


def test_event_with_children_cannot_be_deleted(session: Session, make: Factory) -> None:
    event = make.event()
    make.guest(event)

    session.delete(event)
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
