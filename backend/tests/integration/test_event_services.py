"""Revision control, archiving, organizer scoping and event-owned records.

Covers domain BR-REV, BR-ARC, BR-ISO and database design §5, §7, §13.
"""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, DomainValidationError, NotFoundError
from app.models import Guest, GuestPreference, HouseholdMember, SeatingConstraint, VenueTable
from app.models.enums import AttendanceStatus, GroupingRule
from app.services import event_inputs as inputs
from app.services.events import (
    EventRef,
    archive_event,
    create_event,
    guard_event,
    load_event,
    set_winter_event,
    update_event_details,
)


def revisions(session: Session, ref: EventRef) -> tuple[int, int]:
    event = load_event(session, ref)
    session.commit()
    return event.revision, event.input_revision


def seated_world(world: Any) -> dict[str, Any]:
    """Venue, zone, two tables and two guests, created through the services."""
    world.apply(inputs.create_venue, name="Hall")
    zone = world.apply(inputs.create_zone, name="Garden")
    t1 = world.apply(inputs.create_table, label="T1", capacity=4, zone_id=zone.id)
    t2 = world.apply(inputs.create_table, label="T2", capacity=4)
    asha = world.apply(
        inputs.create_guest, full_name="Asha", attendance_status=AttendanceStatus.CONFIRMED
    )
    ravi = world.apply(
        inputs.create_guest, full_name="Ravi", attendance_status=AttendanceStatus.CONFIRMED
    )
    return {"zone": zone, "t1": t1, "t2": t2, "asha": asha, "ravi": ravi}


# --- creation and revisions ------------------------------------------------------


def test_create_event_starts_at_revision_one(db: Session, world: Any) -> None:
    assert revisions(db, world.ref) == (1, 1)


def test_create_event_requires_an_existing_organizer(db: Session) -> None:
    with pytest.raises(NotFoundError):
        create_event(db, uuid.uuid4(), name="Ghost")


def test_cosmetic_change_increments_revision_only(db: Session, world: Any) -> None:
    update_event_details(
        db,
        world.ref,
        1,
        name="Reception",
        starts_at=None,
        timezone="Asia/Kolkata",
        challenges_enabled=True,
    )

    assert revisions(db, world.ref) == (2, 1)
    assert load_event(db, world.ref).name == "Reception"


def test_input_change_increments_both_revisions(db: Session, world: Any) -> None:
    set_winter_event(db, world.ref, 1, is_winter_event=True)

    assert revisions(db, world.ref) == (2, 2)


def test_unchanged_input_value_increments_revision_only(db: Session, world: Any) -> None:
    set_winter_event(db, world.ref, 1, is_winter_event=False)  # already False

    assert revisions(db, world.ref) == (2, 1)


@pytest.mark.parametrize(
    ("operation", "input_change"),
    [
        pytest.param(
            lambda w, s: w.apply(inputs.rename_table, s["t1"].id, label="Top"),
            False,
            id="rename-table",
        ),
        pytest.param(
            lambda w, s: w.apply(inputs.rename_guest, s["asha"].id, full_name="A"),
            False,
            id="rename-guest",
        ),
        pytest.param(
            lambda w, s: w.apply(inputs.rename_zone, s["zone"].id, name="Lawn"),
            False,
            id="rename-zone",
        ),
        pytest.param(
            lambda w, s: w.apply(inputs.rename_venue, name="Palace"), False, id="rename-venue"
        ),
        pytest.param(
            lambda w, s: w.apply(
                inputs.update_table,
                s["t1"].id,
                capacity=6,
                is_accessible=False,
                warmth_level=0,
                is_active=True,
                zone_id=s["zone"].id,
            ),
            True,
            id="table-capacity",
        ),
        pytest.param(
            lambda w, s: w.apply(
                inputs.update_guest_seating,
                s["asha"].id,
                attendance_status=AttendanceStatus.DECLINED,
                requires_accessible_seating=False,
            ),
            True,
            id="attendance",
        ),
        pytest.param(
            lambda w, s: w.apply(inputs.add_companion, s["asha"].id, s["ravi"].id),
            True,
            id="companion",
        ),
        pytest.param(lambda w, s: w.apply(inputs.lock_table, s["t2"].id), True, id="lock"),
        pytest.param(
            lambda w, s: w.apply(inputs.create_household, name="Rao"), True, id="household"
        ),
    ],
)
def test_revision_semantics_per_operation(
    db: Session, world: Any, operation: Callable[[Any, dict[str, Any]], Any], input_change: bool
) -> None:
    setup = seated_world(world)
    before = revisions(db, world.ref)

    operation(world, setup)

    after = revisions(db, world.ref)
    assert after[0] == before[0] + 1
    assert after[1] == before[1] + (1 if input_change else 0)


# --- stale revisions and archived events ---------------------------------------------


def test_stale_revision_is_rejected_with_current_revision(db: Session, world: Any) -> None:
    set_winter_event(db, world.ref, 1, is_winter_event=True)

    with pytest.raises(ConflictError) as excinfo:
        update_event_details(
            db, world.ref, 1, name="Late", starts_at=None, timezone=None, challenges_enabled=False
        )

    assert excinfo.value.details == {"reason": "revision_mismatch", "current_revision": 2}
    assert load_event(db, world.ref).name == "Wedding"


def test_lost_update_is_prevented(db: Session, world: Any) -> None:
    # Two clients read revision 1; only the first write succeeds.
    inputs.create_venue(db, world.ref, 1, name="Hall")

    with pytest.raises(ConflictError):
        inputs.create_venue(db, world.ref, 1, name="Other hall")


@pytest.mark.parametrize("bad", [0, -1, True])
def test_invalid_expected_revision_is_rejected(db: Session, world: Any, bad: int) -> None:
    with pytest.raises(DomainValidationError):
        guard_event(db, world.ref, bad)


def test_archived_event_rejects_every_mutation(db: Session, world: Any) -> None:
    setup = seated_world(world)
    world.apply(archive_event)
    assert load_event(db, world.ref).archived_at is not None

    mutations: list[Callable[[], Any]] = [
        lambda: set_winter_event(db, world.ref, world.revision, is_winter_event=True),
        lambda: update_event_details(
            db,
            world.ref,
            world.revision,
            name="X",
            starts_at=None,
            timezone=None,
            challenges_enabled=False,
        ),
        lambda: archive_event(db, world.ref, world.revision),
        lambda: inputs.rename_guest(db, world.ref, world.revision, setup["asha"].id, full_name="X"),
        lambda: inputs.create_guest(db, world.ref, world.revision, full_name="New"),
        lambda: inputs.lock_table(db, world.ref, world.revision, setup["t1"].id),
    ]
    for mutation in mutations:
        with pytest.raises(ConflictError) as excinfo:
            mutation()
        assert excinfo.value.details == {"reason": "archived"}

    # Reads still work.
    assert db.get(Guest, setup["asha"].id) is not None


# --- organizer scoping and cross-event references --------------------------------------------


def test_other_organizer_cannot_see_or_change_the_event(
    db: Session, world: Any, new_world: Callable[..., Any]
) -> None:
    intruder = new_world(db)
    foreign_ref = EventRef(intruder.ref.organizer_id, world.ref.event_id)

    with pytest.raises(NotFoundError):
        load_event(db, foreign_ref)
    with pytest.raises(NotFoundError):
        set_winter_event(db, foreign_ref, 1, is_winter_event=True)
    assert revisions(db, world.ref) == (1, 1)


def test_unknown_event_is_not_found(db: Session, world: Any) -> None:
    with pytest.raises(NotFoundError):
        set_winter_event(
            db, EventRef(world.ref.organizer_id, uuid.uuid4()), 1, is_winter_event=True
        )


def test_new_records_take_event_id_from_the_guarded_event(db: Session, world: Any) -> None:
    setup = seated_world(world)

    for obj in (setup["zone"], setup["t1"], setup["asha"]):
        assert obj.event_id == world.ref.event_id


def test_cross_event_references_are_not_found(
    db: Session, world: Any, new_world: Callable[..., Any]
) -> None:
    mine = seated_world(world)
    other = new_world(db)
    theirs = seated_world(other)
    household = world.apply(inputs.create_household, name="Rao")

    cases: list[Callable[[], Any]] = [
        lambda: inputs.add_household_member(
            db, world.ref, world.revision, household.id, theirs["asha"].id
        ),
        lambda: inputs.add_companion(
            db, world.ref, world.revision, mine["asha"].id, theirs["ravi"].id
        ),
        lambda: inputs.add_preferred_zone(
            db, world.ref, world.revision, mine["asha"].id, theirs["zone"].id
        ),
        lambda: inputs.pin_guest(db, world.ref, world.revision, mine["asha"].id, theirs["t1"].id),
        lambda: inputs.add_keep_apart(
            db, world.ref, world.revision, mine["asha"].id, theirs["ravi"].id
        ),
        lambda: inputs.lock_table(db, world.ref, world.revision, theirs["t2"].id),
        lambda: inputs.create_table(
            db, world.ref, world.revision, label="X", capacity=2, zone_id=theirs["zone"].id
        ),
        lambda: inputs.rename_guest(
            db, world.ref, world.revision, theirs["asha"].id, full_name="X"
        ),
        lambda: inputs.delete_table(db, world.ref, world.revision, theirs["t1"].id),
    ]
    before, other_before = revisions(db, world.ref), revisions(db, other.ref)
    for case in cases:
        with pytest.raises(NotFoundError):
            case()
    assert revisions(db, world.ref) == before  # nothing changed, nothing bumped
    assert revisions(db, other.ref) == other_before


# --- validation, uniqueness and delete rules ------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"capacity": 0},
        {"capacity": 2, "warmth_level": 4},
        {"capacity": 2, "warmth_level": -1},
        {"capacity": True},
    ],
)
def test_table_values_are_validated(db: Session, world: Any, kwargs: dict[str, Any]) -> None:
    world.apply(inputs.create_venue, name="Hall")

    with pytest.raises(DomainValidationError):
        inputs.create_table(db, world.ref, world.revision, label="T", **kwargs)


def test_table_requires_a_venue(db: Session, world: Any) -> None:
    with pytest.raises(DomainValidationError):
        inputs.create_table(db, world.ref, world.revision, label="T", capacity=2)


def test_keep_apart_is_stored_in_canonical_order(db: Session, world: Any) -> None:
    setup = seated_world(world)
    high, low = sorted([setup["asha"].id, setup["ravi"].id], reverse=True)

    rule = world.apply(inputs.add_keep_apart, high, low)

    assert (rule.guest_id, rule.other_guest_id) == (low, high)
    with pytest.raises(DomainValidationError):
        inputs.add_keep_apart(db, world.ref, world.revision, low, low)


def test_second_household_membership_is_a_conflict(db: Session, world: Any) -> None:
    setup = seated_world(world)
    first = world.apply(inputs.create_household, name="A", grouping_rule=GroupingRule.REQUIRED)
    second = world.apply(inputs.create_household, name="B")
    world.apply(inputs.add_household_member, first.id, setup["asha"].id)

    with pytest.raises(ConflictError):
        inputs.add_household_member(db, world.ref, world.revision, second.id, setup["asha"].id)


def test_database_conflict_rolls_back_the_whole_mutation(db: Session, world: Any) -> None:
    # Duplicate table label passes service checks and fails at commit on the
    # unique constraint; the revision increment in the same transaction must
    # be rolled back too.
    world.apply(inputs.create_venue, name="Hall")
    world.apply(inputs.create_table, label="T1", capacity=4)
    before = revisions(db, world.ref)

    with pytest.raises(ConflictError) as excinfo:
        inputs.create_table(db, world.ref, world.revision, label="T1", capacity=4)

    assert "UNIQUE" not in excinfo.value.message  # no database details leak
    assert revisions(db, world.ref) == before
    assert db.execute(sa.select(sa.func.count()).select_from(VenueTable)).scalar_one() == 1


def test_deleting_a_guest_cascades_inputs_and_bumps_input_revision(db: Session, world: Any) -> None:
    setup = seated_world(world)
    household = world.apply(inputs.create_household, name="Rao")
    world.apply(inputs.add_household_member, household.id, setup["asha"].id)
    world.apply(inputs.add_companion, setup["ravi"].id, setup["asha"].id)
    world.apply(inputs.pin_guest, setup["asha"].id, setup["t1"].id)
    before = revisions(db, world.ref)

    world.apply(inputs.delete_guest, setup["asha"].id)

    assert revisions(db, world.ref) == (before[0] + 1, before[1] + 1)
    for model in (HouseholdMember, GuestPreference, SeatingConstraint):
        assert db.execute(sa.select(sa.func.count()).select_from(model)).scalar_one() == 0


def test_tables_and_zones_in_use_cannot_be_deleted(db: Session, world: Any) -> None:
    setup = seated_world(world)
    world.apply(inputs.pin_guest, setup["asha"].id, setup["t1"].id)

    with pytest.raises(ConflictError) as table_error:
        inputs.delete_table(db, world.ref, world.revision, setup["t1"].id)
    with pytest.raises(ConflictError) as zone_error:
        inputs.delete_zone(db, world.ref, world.revision, setup["zone"].id)

    assert table_error.value.details == {"reason": "in_use"}
    assert zone_error.value.details == {"reason": "in_use"}
    world.apply(inputs.delete_table, setup["t2"].id)  # unused table: allowed


def test_delete_constraint_and_preference(db: Session, world: Any) -> None:
    setup = seated_world(world)
    lock = world.apply(inputs.lock_table, setup["t1"].id)
    warmth = world.apply(inputs.add_warmth_sensitivity, setup["asha"].id, 2)

    world.apply(inputs.delete_constraint, lock.id)
    world.apply(inputs.delete_preference, warmth.id)

    assert db.get(SeatingConstraint, lock.id) is None
    assert db.get(GuestPreference, warmth.id) is None


def test_household_rules(db: Session, world: Any) -> None:
    setup = seated_world(world)
    household = world.apply(inputs.create_household, name="Rao")
    world.apply(inputs.add_household_member, household.id, setup["asha"].id)
    before = revisions(db, world.ref)

    world.apply(
        inputs.set_household_grouping_rule, household.id, grouping_rule=GroupingRule.REQUIRED
    )
    world.apply(inputs.rename_household, household.id, name="Rao family")
    after = revisions(db, world.ref)
    world.apply(inputs.remove_household_member, setup["asha"].id)
    world.apply(inputs.delete_household, household.id)

    assert after == (before[0] + 2, before[1] + 1)
    with pytest.raises(NotFoundError):
        inputs.remove_household_member(db, world.ref, world.revision, setup["asha"].id)
