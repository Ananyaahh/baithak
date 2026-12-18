"""Canonical optimization input snapshots (database design §6.11; domain §4.1).

A snapshot records exactly what a run or a manual plan was based on: IDs and
solver-relevant attributes only, never names or labels (design §4.4). It is
built after the event has been guarded, so the inputs are stable.

Excluded guests (BR-ATT-2/3) are left out, and every constraint or
preference that involves one is reported as an ignored item (D21, BR-INC).
Warmth preferences of a non-winter event are reported as ignored with reason
``NOT_WINTER_EVENT`` (BR-INC-2, marked Proposed in the specification).
"""

import hashlib
import json
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.exceptions import DomainValidationError
from app.models import (
    Event,
    Guest,
    GuestPreference,
    Household,
    HouseholdMember,
    InputSnapshot,
    SeatingConstraint,
    VenueTable,
    Zone,
)
from app.models.enums import AttendanceStatus, ConstraintType, GroupingRule, PreferenceType

SNAPSHOT_FORMAT_VERSION = 1

GUEST_EXCLUDED = "GUEST_EXCLUDED"
NOT_WINTER_EVENT = "NOT_WINTER_EVENT"


@dataclass(frozen=True)
class SnapshotData:
    content: dict[str, Any]
    ignored_items: list[dict[str, str]]
    snapshot_hash: str


def canonical_bytes(content: dict[str, Any]) -> bytes:
    """Sorted keys, no whitespace, UTF-8 (design §6.11)."""
    return json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def snapshot_hash(content: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_bytes(content)).hexdigest()


def included_statuses(include_invited: bool) -> set[AttendanceStatus]:
    statuses = {AttendanceStatus.CONFIRMED}
    if include_invited:
        statuses.add(AttendanceStatus.INVITED)
    return statuses


def _ignored(item_type: str, item_id: Any, reason: str) -> dict[str, str]:
    return {"item_type": item_type, "item_id": str(item_id), "reason": reason}


def build_snapshot(session: Session, event: Event, *, include_invited: bool) -> SnapshotData:
    event_id = event.id
    guests = session.execute(sa.select(Guest).where(Guest.event_id == event_id)).scalars().all()
    statuses = included_statuses(include_invited)
    included = {g.id for g in guests if g.attendance_status in statuses}
    ignored: list[dict[str, str]] = []

    tables = (
        session.execute(sa.select(VenueTable).where(VenueTable.event_id == event_id))
        .scalars()
        .all()
    )
    zone_ids = session.execute(sa.select(Zone.id).where(Zone.event_id == event_id)).scalars().all()

    members = session.execute(
        sa.select(HouseholdMember.household_id, HouseholdMember.guest_id)
        .join(Household, Household.id == HouseholdMember.household_id)
        .where(
            HouseholdMember.event_id == event_id,
            Household.grouping_rule == GroupingRule.REQUIRED,
        )
    ).all()
    required: dict[str, list[str]] = {}
    for household_id, guest_id in members:
        if guest_id in included:
            required.setdefault(str(household_id), []).append(str(guest_id))

    keep_apart: list[dict[str, Any]] = []
    pins: list[dict[str, str]] = []
    locks: list[dict[str, str]] = []
    constraints = (
        session.execute(sa.select(SeatingConstraint).where(SeatingConstraint.event_id == event_id))
        .scalars()
        .all()
    )
    for c in constraints:
        if c.constraint_type is ConstraintType.LOCK_TABLE:
            locks.append({"id": str(c.id), "table_id": str(c.table_id)})
        elif c.constraint_type is ConstraintType.KEEP_APART:
            if c.guest_id in included and c.other_guest_id in included:
                keep_apart.append(
                    {"id": str(c.id), "guest_ids": [str(c.guest_id), str(c.other_guest_id)]}
                )
            else:
                ignored.append(_ignored("SEATING_CONSTRAINT", c.id, GUEST_EXCLUDED))
        elif c.guest_id in included:
            pins.append({"id": str(c.id), "guest_id": str(c.guest_id), "table_id": str(c.table_id)})
        else:
            ignored.append(_ignored("SEATING_CONSTRAINT", c.id, GUEST_EXCLUDED))

    preferred_zones: list[dict[str, str]] = []
    companions: list[dict[str, str]] = []
    warmth: list[dict[str, Any]] = []
    preferences = (
        session.execute(sa.select(GuestPreference).where(GuestPreference.event_id == event_id))
        .scalars()
        .all()
    )
    for p in preferences:
        involved = {p.guest_id} | ({p.companion_guest_id} if p.companion_guest_id else set())
        if not involved <= included:
            ignored.append(_ignored("GUEST_PREFERENCE", p.id, GUEST_EXCLUDED))
        elif p.preference_type is PreferenceType.PREFERRED_ZONE:
            preferred_zones.append(
                {"id": str(p.id), "guest_id": str(p.guest_id), "zone_id": str(p.zone_id)}
            )
        elif p.preference_type is PreferenceType.COMPANION:
            companions.append(
                {
                    "id": str(p.id),
                    "guest_id": str(p.guest_id),
                    "companion_guest_id": str(p.companion_guest_id),
                }
            )
        elif not event.is_winter_event:
            ignored.append(_ignored("GUEST_PREFERENCE", p.id, NOT_WINTER_EVENT))
        else:
            warmth.append(
                {"id": str(p.id), "guest_id": str(p.guest_id), "sensitivity": p.warmth_sensitivity}
            )

    def by_id(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted(items, key=lambda item: item["id"])

    content: dict[str, Any] = {
        "format_version": SNAPSHOT_FORMAT_VERSION,
        "include_invited": include_invited,
        "is_winter_event": event.is_winter_event,
        "zone_ids": sorted(str(z) for z in zone_ids),
        "tables": by_id(
            [
                {
                    "id": str(t.id),
                    "zone_id": str(t.zone_id) if t.zone_id else None,
                    "capacity": t.capacity,
                    "is_accessible": t.is_accessible,
                    "warmth_level": t.warmth_level,
                    "is_active": t.is_active,
                }
                for t in tables
            ]
        ),
        "guests": by_id(
            [
                {"id": str(g.id), "requires_accessible_seating": g.requires_accessible_seating}
                for g in guests
                if g.id in included
            ]
        ),
        "excluded_guest_ids": sorted(str(g.id) for g in guests if g.id not in included),
        "required_households": [
            {"id": household_id, "member_ids": sorted(member_ids)}
            for household_id, member_ids in sorted(required.items())
        ],
        "keep_apart": by_id(keep_apart),
        "pins": by_id(pins),
        "locks": by_id(locks),
        "preferred_zones": by_id(preferred_zones),
        "companions": by_id(companions),
        "warmth": by_id(warmth),
    }
    ignored.sort(key=lambda item: (item["item_type"], item["item_id"]))
    return SnapshotData(
        content=content, ignored_items=ignored, snapshot_hash=snapshot_hash(content)
    )


def store_snapshot(session: Session, event: Event, data: SnapshotData) -> InputSnapshot:
    snapshot = InputSnapshot(
        event_id=event.id,
        input_revision=event.input_revision,
        include_invited=data.content["include_invited"],
        format_version=SNAPSHOT_FORMAT_VERSION,
        snapshot=data.content,
        snapshot_hash=data.snapshot_hash,
        ignored_items=data.ignored_items,
    )
    session.add(snapshot)
    return snapshot


NO_INCLUDED_GUESTS = "no_included_guests"


def require_included_guests(content: dict[str, Any]) -> None:
    """D29 / BR-INC-3: optimization and manual plans need at least one included guest."""
    if not content["guests"]:
        raise DomainValidationError(
            "The event has no included guests to seat.",
            details={"reason": NO_INCLUDED_GUESTS},
        )
