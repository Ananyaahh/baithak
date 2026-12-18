"""Mutations of an event's configuration: venue, zones, tables, guests,
households, memberships, preferences and constraints.

Rules (docs/domain-specification.md §4.12, §5; database design §5, §7, §13):

* Every function guards the event first (revision, archived state, lock),
  then increments ``revision``; ``input_revision`` too when an optimization
  input changed. The new revisions are returned with the result.
* ``event_id`` of every new row is taken from the guarded event, never from
  the caller. Every referenced record is loaded *within that event*; a record
  of another event is reported as not found. Composite foreign keys reject
  anything that slips through.
* Domain ranges are checked here (422) before the database CHECKs (409).
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, DomainValidationError, NotFoundError
from app.models import (
    Assignment,
    Guest,
    GuestPreference,
    Household,
    HouseholdMember,
    SeatingConstraint,
    Venue,
    VenueTable,
    Zone,
)
from app.models.enums import AttendanceStatus, ConstraintType, GroupingRule, PreferenceType
from app.services.events import EventRef, guard_event, increment_revision, unit_of_work


@dataclass(frozen=True)
class Changed[T]:
    """Result of a configuration mutation: the record and the event's new revisions."""

    value: T
    revision: int
    input_revision: int


@dataclass
class _Mutation:
    input_change: bool
    revision: int = 0
    input_revision: int = 0


@contextmanager
def _mutation(
    session: Session, ref: EventRef, expected_revision: int, *, input_change: bool
) -> Iterator[_Mutation]:
    with unit_of_work(session):
        guard_event(session, ref, expected_revision)
        mutation = _Mutation(input_change=input_change)
        yield mutation
        event = increment_revision(session, ref, input_change=mutation.input_change)
        mutation.revision = event.revision
        mutation.input_revision = event.input_revision


def _result[T](mutation: _Mutation, value: T) -> Changed[T]:
    return Changed(value=value, revision=mutation.revision, input_revision=mutation.input_revision)


def get_in_event[M](session: Session, model: type[M], ref: EventRef, entity_id: uuid.UUID) -> M:
    """Load a record of ``model`` that belongs to the event, or raise 404."""
    columns: Any = model
    obj = session.execute(
        sa.select(model).where(columns.id == entity_id, columns.event_id == ref.event_id)
    ).scalar_one_or_none()
    if obj is None:
        raise NotFoundError(f"{model.__name__} not found.")
    return obj


def _name(value: str, field: str = "name") -> str:
    stripped = value.strip()
    if not stripped:
        raise DomainValidationError(f"{field} must not be empty.")
    return stripped


def _int_in_range(value: int, field: str, low: int, high: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise DomainValidationError(f"{field} must be an integer.")
    if value < low or (high is not None and value > high):
        bounds = f"between {low} and {high}" if high is not None else f"at least {low}"
        raise DomainValidationError(f"{field} must be {bounds}.")
    return value


def _venue(session: Session, ref: EventRef) -> Venue:
    venue = session.execute(
        sa.select(Venue).where(Venue.event_id == ref.event_id)
    ).scalar_one_or_none()
    if venue is None:
        raise DomainValidationError("The event has no venue yet.")
    return venue


def _exists(session: Session, statement: sa.Select[Any]) -> bool:
    return session.execute(sa.select(statement.exists())).scalar_one()


# --- venue -------------------------------------------------------------------


def create_venue(
    session: Session, ref: EventRef, expected_revision: int, *, name: str
) -> Changed[Venue]:
    """One venue per event (OQ-3). A venue alone has no seats, so this is not an
    optimization-input change; only ``revision`` is incremented."""
    with _mutation(session, ref, expected_revision, input_change=False) as mutation:
        if _exists(session, sa.select(Venue.id).where(Venue.event_id == ref.event_id)):
            raise ConflictError("The event already has a venue.")
        venue = Venue(event_id=ref.event_id, name=_name(name))
        session.add(venue)
    return _result(mutation, venue)


def rename_venue(
    session: Session, ref: EventRef, expected_revision: int, *, name: str
) -> Changed[Venue]:
    with _mutation(session, ref, expected_revision, input_change=False) as mutation:
        venue = _venue(session, ref)
        venue.name = _name(name)
    return _result(mutation, venue)


# --- zones -------------------------------------------------------------------


def create_zone(
    session: Session, ref: EventRef, expected_revision: int, *, name: str
) -> Changed[Zone]:
    with _mutation(session, ref, expected_revision, input_change=True) as mutation:
        venue = _venue(session, ref)
        zone = Zone(event_id=ref.event_id, venue_id=venue.id, name=_name(name))
        session.add(zone)
    return _result(mutation, zone)


def rename_zone(
    session: Session, ref: EventRef, expected_revision: int, zone_id: uuid.UUID, *, name: str
) -> Changed[Zone]:
    with _mutation(session, ref, expected_revision, input_change=False) as mutation:
        zone = get_in_event(session, Zone, ref, zone_id)
        zone.name = _name(name)
    return _result(mutation, zone)


def delete_zone(
    session: Session, ref: EventRef, expected_revision: int, zone_id: uuid.UUID
) -> Changed[None]:
    with _mutation(session, ref, expected_revision, input_change=True) as mutation:
        zone = get_in_event(session, Zone, ref, zone_id)
        referenced = _exists(
            session, sa.select(VenueTable.id).where(VenueTable.zone_id == zone_id)
        ) or _exists(
            session, sa.select(GuestPreference.id).where(GuestPreference.zone_id == zone_id)
        )
        if referenced:
            raise ConflictError(
                "The zone is used by tables or preferences.", details={"reason": "in_use"}
            )
        session.delete(zone)
    return _result(mutation, None)


# --- tables ------------------------------------------------------------------


def _optional_zone(session: Session, ref: EventRef, zone_id: uuid.UUID | None) -> uuid.UUID | None:
    if zone_id is None:
        return None
    return get_in_event(session, Zone, ref, zone_id).id


def create_table(
    session: Session,
    ref: EventRef,
    expected_revision: int,
    *,
    label: str,
    capacity: int,
    is_accessible: bool = False,
    warmth_level: int = 0,
    is_active: bool = True,
    zone_id: uuid.UUID | None = None,
) -> Changed[VenueTable]:
    with _mutation(session, ref, expected_revision, input_change=True) as mutation:
        venue = _venue(session, ref)
        table = VenueTable(
            event_id=ref.event_id,
            venue_id=venue.id,
            zone_id=_optional_zone(session, ref, zone_id),
            label=_name(label, "label"),
            capacity=_int_in_range(capacity, "capacity", 1),
            is_accessible=is_accessible,
            warmth_level=_int_in_range(warmth_level, "warmth_level", 0, 3),
            is_active=is_active,
        )
        session.add(table)
    return _result(mutation, table)


def update_table(
    session: Session,
    ref: EventRef,
    expected_revision: int,
    table_id: uuid.UUID,
    *,
    capacity: int,
    is_accessible: bool,
    warmth_level: int,
    is_active: bool,
    zone_id: uuid.UUID | None,
) -> Changed[VenueTable]:
    """Replace the table's optimization-relevant settings."""
    with _mutation(session, ref, expected_revision, input_change=False) as mutation:
        table = get_in_event(session, VenueTable, ref, table_id)
        new_values = {
            "capacity": _int_in_range(capacity, "capacity", 1),
            "is_accessible": is_accessible,
            "warmth_level": _int_in_range(warmth_level, "warmth_level", 0, 3),
            "is_active": is_active,
            "zone_id": _optional_zone(session, ref, zone_id),
        }
        for key, value in new_values.items():
            if getattr(table, key) != value:
                setattr(table, key, value)
                mutation.input_change = True
    return _result(mutation, table)


def rename_table(
    session: Session, ref: EventRef, expected_revision: int, table_id: uuid.UUID, *, label: str
) -> Changed[VenueTable]:
    with _mutation(session, ref, expected_revision, input_change=False) as mutation:
        table = get_in_event(session, VenueTable, ref, table_id)
        table.label = _name(label, "label")
    return _result(mutation, table)


def delete_table(
    session: Session, ref: EventRef, expected_revision: int, table_id: uuid.UUID
) -> Changed[None]:
    """Only never-used tables can be deleted; otherwise deactivate (design §13)."""
    with _mutation(session, ref, expected_revision, input_change=True) as mutation:
        table = get_in_event(session, VenueTable, ref, table_id)
        referenced = _exists(
            session, sa.select(Assignment.id).where(Assignment.table_id == table_id)
        ) or _exists(
            session, sa.select(SeatingConstraint.id).where(SeatingConstraint.table_id == table_id)
        )
        if referenced:
            raise ConflictError(
                "The table is used by a plan, pin or lock; deactivate it instead.",
                details={"reason": "in_use"},
            )
        session.delete(table)
    return _result(mutation, None)


# --- guests ------------------------------------------------------------------


def create_guest(
    session: Session,
    ref: EventRef,
    expected_revision: int,
    *,
    full_name: str,
    attendance_status: AttendanceStatus = AttendanceStatus.INVITED,
    requires_accessible_seating: bool = False,
) -> Changed[Guest]:
    with _mutation(session, ref, expected_revision, input_change=True) as mutation:
        guest = Guest(
            event_id=ref.event_id,
            full_name=_name(full_name, "full_name"),
            attendance_status=AttendanceStatus(attendance_status),
            requires_accessible_seating=requires_accessible_seating,
        )
        session.add(guest)
    return _result(mutation, guest)


def update_guest_seating(
    session: Session,
    ref: EventRef,
    expected_revision: int,
    guest_id: uuid.UUID,
    *,
    attendance_status: AttendanceStatus,
    requires_accessible_seating: bool,
) -> Changed[Guest]:
    with _mutation(session, ref, expected_revision, input_change=False) as mutation:
        guest = get_in_event(session, Guest, ref, guest_id)
        status = AttendanceStatus(attendance_status)
        if guest.attendance_status != status:
            guest.attendance_status = status
            mutation.input_change = True
        if guest.requires_accessible_seating != requires_accessible_seating:
            guest.requires_accessible_seating = requires_accessible_seating
            mutation.input_change = True
    return _result(mutation, guest)


def rename_guest(
    session: Session, ref: EventRef, expected_revision: int, guest_id: uuid.UUID, *, full_name: str
) -> Changed[Guest]:
    with _mutation(session, ref, expected_revision, input_change=False) as mutation:
        guest = get_in_event(session, Guest, ref, guest_id)
        guest.full_name = _name(full_name, "full_name")
    return _result(mutation, guest)


def delete_guest(
    session: Session, ref: EventRef, expected_revision: int, guest_id: uuid.UUID
) -> Changed[None]:
    """Only never-assigned guests can be deleted; otherwise cancel (design §13).
    Memberships, preferences and constraints naming the guest are cascaded."""
    with _mutation(session, ref, expected_revision, input_change=True) as mutation:
        guest = get_in_event(session, Guest, ref, guest_id)
        if _exists(session, sa.select(Assignment.id).where(Assignment.guest_id == guest_id)):
            raise ConflictError(
                "The guest appears in a stored plan; set attendance to CANCELLED instead.",
                details={"reason": "in_use"},
            )
        session.delete(guest)
    return _result(mutation, None)


# --- households --------------------------------------------------------------


def create_household(
    session: Session,
    ref: EventRef,
    expected_revision: int,
    *,
    name: str,
    grouping_rule: GroupingRule = GroupingRule.NONE,
) -> Changed[Household]:
    with _mutation(session, ref, expected_revision, input_change=True) as mutation:
        household = Household(
            event_id=ref.event_id, name=_name(name), grouping_rule=GroupingRule(grouping_rule)
        )
        session.add(household)
    return _result(mutation, household)


def set_household_grouping_rule(
    session: Session,
    ref: EventRef,
    expected_revision: int,
    household_id: uuid.UUID,
    *,
    grouping_rule: GroupingRule,
) -> Changed[Household]:
    with _mutation(session, ref, expected_revision, input_change=False) as mutation:
        household = get_in_event(session, Household, ref, household_id)
        rule = GroupingRule(grouping_rule)
        if household.grouping_rule != rule:
            household.grouping_rule = rule
            mutation.input_change = True
    return _result(mutation, household)


def rename_household(
    session: Session, ref: EventRef, expected_revision: int, household_id: uuid.UUID, *, name: str
) -> Changed[Household]:
    with _mutation(session, ref, expected_revision, input_change=False) as mutation:
        household = get_in_event(session, Household, ref, household_id)
        household.name = _name(name)
    return _result(mutation, household)


def delete_household(
    session: Session, ref: EventRef, expected_revision: int, household_id: uuid.UUID
) -> Changed[None]:
    """Memberships are cascaded; the guests remain."""
    with _mutation(session, ref, expected_revision, input_change=True) as mutation:
        session.delete(get_in_event(session, Household, ref, household_id))
    return _result(mutation, None)


def add_household_member(
    session: Session,
    ref: EventRef,
    expected_revision: int,
    household_id: uuid.UUID,
    guest_id: uuid.UUID,
) -> Changed[HouseholdMember]:
    with _mutation(session, ref, expected_revision, input_change=True) as mutation:
        household = get_in_event(session, Household, ref, household_id)
        guest = get_in_event(session, Guest, ref, guest_id)
        if _exists(
            session, sa.select(HouseholdMember.id).where(HouseholdMember.guest_id == guest.id)
        ):
            raise ConflictError(
                "The guest already belongs to a household.", details={"reason": "already_member"}
            )
        member = HouseholdMember(
            event_id=ref.event_id, household_id=household.id, guest_id=guest.id
        )
        session.add(member)
    return _result(mutation, member)


def remove_household_member(
    session: Session, ref: EventRef, expected_revision: int, guest_id: uuid.UUID
) -> Changed[None]:
    with _mutation(session, ref, expected_revision, input_change=True) as mutation:
        member = session.execute(
            sa.select(HouseholdMember).where(
                HouseholdMember.event_id == ref.event_id, HouseholdMember.guest_id == guest_id
            )
        ).scalar_one_or_none()
        if member is None:
            raise NotFoundError("HouseholdMember not found.")
        session.delete(member)
    return _result(mutation, None)


# --- preferences (soft) --------------------------------------------------------


def _add_preference(
    session: Session, ref: EventRef, expected_revision: int, **values: Any
) -> Changed[GuestPreference]:
    with _mutation(session, ref, expected_revision, input_change=True) as mutation:
        guest = get_in_event(session, Guest, ref, values.pop("guest_id"))
        if values.get("zone_id") is not None:
            get_in_event(session, Zone, ref, values["zone_id"])
        if values.get("companion_guest_id") is not None:
            companion = get_in_event(session, Guest, ref, values["companion_guest_id"])
            if companion.id == guest.id:
                raise DomainValidationError("A guest cannot be their own companion.")
        preference = GuestPreference(event_id=ref.event_id, guest_id=guest.id, **values)
        session.add(preference)
    return _result(mutation, preference)


def add_preferred_zone(
    session: Session, ref: EventRef, expected_revision: int, guest_id: uuid.UUID, zone_id: uuid.UUID
) -> Changed[GuestPreference]:
    return _add_preference(
        session,
        ref,
        expected_revision,
        guest_id=guest_id,
        preference_type=PreferenceType.PREFERRED_ZONE,
        zone_id=zone_id,
    )


def add_companion(
    session: Session,
    ref: EventRef,
    expected_revision: int,
    guest_id: uuid.UUID,
    companion_guest_id: uuid.UUID,
) -> Changed[GuestPreference]:
    return _add_preference(
        session,
        ref,
        expected_revision,
        guest_id=guest_id,
        preference_type=PreferenceType.COMPANION,
        companion_guest_id=companion_guest_id,
    )


def add_warmth_sensitivity(
    session: Session, ref: EventRef, expected_revision: int, guest_id: uuid.UUID, sensitivity: int
) -> Changed[GuestPreference]:
    return _add_preference(
        session,
        ref,
        expected_revision,
        guest_id=guest_id,
        preference_type=PreferenceType.WARMTH_SENSITIVITY,
        warmth_sensitivity=_int_in_range(sensitivity, "sensitivity", 1, 3),
    )


def delete_preference(
    session: Session, ref: EventRef, expected_revision: int, preference_id: uuid.UUID
) -> Changed[None]:
    with _mutation(session, ref, expected_revision, input_change=True) as mutation:
        session.delete(get_in_event(session, GuestPreference, ref, preference_id))
    return _result(mutation, None)


# --- constraints (hard) ---------------------------------------------------------


def add_keep_apart(
    session: Session,
    ref: EventRef,
    expected_revision: int,
    guest_id: uuid.UUID,
    other_guest_id: uuid.UUID,
) -> Changed[SeatingConstraint]:
    """Stored in canonical order (``guest_id < other_guest_id``)."""
    with _mutation(session, ref, expected_revision, input_change=True) as mutation:
        first = get_in_event(session, Guest, ref, guest_id)
        second = get_in_event(session, Guest, ref, other_guest_id)
        if first.id == second.id:
            raise DomainValidationError("A keep-apart rule needs two different guests.")
        low, high = sorted((first.id, second.id))
        constraint = SeatingConstraint(
            event_id=ref.event_id,
            constraint_type=ConstraintType.KEEP_APART,
            guest_id=low,
            other_guest_id=high,
        )
        session.add(constraint)
    return _result(mutation, constraint)


def pin_guest(
    session: Session,
    ref: EventRef,
    expected_revision: int,
    guest_id: uuid.UUID,
    table_id: uuid.UUID,
) -> Changed[SeatingConstraint]:
    with _mutation(session, ref, expected_revision, input_change=True) as mutation:
        guest = get_in_event(session, Guest, ref, guest_id)
        table = get_in_event(session, VenueTable, ref, table_id)
        constraint = SeatingConstraint(
            event_id=ref.event_id,
            constraint_type=ConstraintType.PIN_TO_TABLE,
            guest_id=guest.id,
            table_id=table.id,
        )
        session.add(constraint)
    return _result(mutation, constraint)


def lock_table(
    session: Session, ref: EventRef, expected_revision: int, table_id: uuid.UUID
) -> Changed[SeatingConstraint]:
    with _mutation(session, ref, expected_revision, input_change=True) as mutation:
        table = get_in_event(session, VenueTable, ref, table_id)
        constraint = SeatingConstraint(
            event_id=ref.event_id, constraint_type=ConstraintType.LOCK_TABLE, table_id=table.id
        )
        session.add(constraint)
    return _result(mutation, constraint)


def delete_constraint(
    session: Session, ref: EventRef, expected_revision: int, constraint_id: uuid.UUID
) -> Changed[None]:
    with _mutation(session, ref, expected_revision, input_change=True) as mutation:
        session.delete(get_in_event(session, SeatingConstraint, ref, constraint_id))
    return _result(mutation, None)
