"""Plan lifecycle: manual edits, publication, current plan and staleness.

* Plans are immutable (design §10.1; enforced by ``app.models.immutability``).
  A manual edit therefore creates a new ``MANUAL`` plan derived from a base
  plan; the base plan is never changed (D16, BR-MAN-1).
* Manual plans pass the same validator as solver plans (BR-MAN-2, BR-VAL).
* Publication checks revision, archived state and staleness in the same
  atomic statement that locks the event (D27, design §11).
* Reads are organizer-scoped: ``get_plan`` and ``get_current_publication``
  resolve the event through ``load_event`` (organizer filter) before touching
  event-owned records, so another organizer's data is reported as missing.
  Reads are allowed on archived events (domain §5).
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, DomainValidationError, NotFoundError
from app.models import (
    Assignment,
    Event,
    InputSnapshot,
    PlanMetric,
    PlanPublication,
    SeatingPlan,
)
from app.models.enums import PlanSource
from app.services.event_inputs import get_in_event
from app.services.events import (
    EventRef,
    guard_event,
    load_event,
    raise_rejection,
    rowcount,
    unit_of_work,
)
from app.services.plan_validation import validate_plan
from app.services.snapshots import build_snapshot, require_included_guests, store_snapshot

PLACEMENT_MANUAL = "MANUAL"
PLACEMENT_CARRIED = "CARRIED_FROM_BASE"


def next_version_number(session: Session, event_id: uuid.UUID) -> int:
    """Event-wide plan version (OQ-13). Call only while the event is locked."""
    current = session.execute(
        sa.select(sa.func.max(SeatingPlan.version_number)).where(SeatingPlan.event_id == event_id)
    ).scalar_one()
    return (current or 0) + 1


def plan_assignment_map(session: Session, plan_id: uuid.UUID) -> dict[str, str]:
    rows = session.execute(
        sa.select(Assignment.guest_id, Assignment.table_id).where(Assignment.plan_id == plan_id)
    ).all()
    return {str(guest_id): str(table_id) for guest_id, table_id in rows}


def current_publication(session: Session, event_id: uuid.UUID) -> PlanPublication | None:
    """The latest publication of the event (design §11), or ``None``."""
    return session.execute(
        sa.select(PlanPublication)
        .where(PlanPublication.event_id == event_id)
        .order_by(PlanPublication.sequence_number.desc())
        .limit(1)
    ).scalar_one_or_none()


def plan_input_revision(session: Session, plan: SeatingPlan) -> int:
    return session.execute(
        sa.select(InputSnapshot.input_revision).where(InputSnapshot.id == plan.input_snapshot_id)
    ).scalar_one()


def is_plan_stale(session: Session, plan: SeatingPlan) -> bool:
    """Stale iff the plan's snapshot predates the event's input revision (design §7.4)."""
    event_input_revision = session.execute(
        sa.select(Event.input_revision).where(Event.id == plan.event_id)
    ).scalar_one()
    return plan_input_revision(session, plan) < event_input_revision


def get_plan(session: Session, ref: EventRef, plan_id: uuid.UUID) -> SeatingPlan:
    """The plan of the organizer's event, or 404 (also for another organizer's event)."""
    load_event(session, ref)
    return get_in_event(session, SeatingPlan, ref, plan_id)


def get_current_publication(session: Session, ref: EventRef) -> PlanPublication | None:
    """The event's current publication, ``None`` if nothing is published, or 404."""
    event = load_event(session, ref)
    return current_publication(session, event.id)


@dataclass(frozen=True)
class PlanDetails:
    """A plan with everything a reader needs, as of the moment it was read.

    ``assignments`` are sorted by guest ID and ``metrics`` by key. Loaded with
    a fixed number of queries, independent of the plan's size.
    """

    plan: SeatingPlan
    input_revision: int
    is_stale: bool
    is_current_publication: bool
    assignments: list[Assignment]
    metrics: list[PlanMetric]


def plan_details(session: Session, plan: SeatingPlan) -> PlanDetails:
    """Assignments, metrics, staleness and the current-publication flag of ``plan``.

    Call only with a plan obtained through an organizer-scoped read
    (``get_plan``, ``get_current_publication``, ``publish_plan``).
    """
    assignments = session.execute(
        sa.select(Assignment).where(Assignment.plan_id == plan.id)
    ).scalars()
    metrics = session.execute(sa.select(PlanMetric).where(PlanMetric.plan_id == plan.id)).scalars()
    current = current_publication(session, plan.event_id)
    return PlanDetails(
        plan=plan,
        input_revision=plan_input_revision(session, plan),
        is_stale=is_plan_stale(session, plan),
        is_current_publication=current is not None and current.plan_id == plan.id,
        assignments=sorted(assignments, key=lambda a: str(a.guest_id)),
        metrics=sorted(metrics, key=lambda m: m.metric_key),
    )


def create_manual_plan(
    session: Session,
    ref: EventRef,
    expected_revision: int,
    base_plan_id: uuid.UUID,
    moves: Mapping[uuid.UUID, uuid.UUID],
) -> SeatingPlan:
    """Create a new MANUAL plan from ``base_plan_id`` with ``moves`` applied.

    ``moves`` maps guest IDs to their new table. Validated against the
    current inputs; any hard-constraint violation raises
    ``DomainValidationError`` (422) with the violations, and nothing is stored.
    """
    with unit_of_work(session):
        event = guard_event(session, ref, expected_revision)
        base = get_in_event(session, SeatingPlan, ref, base_plan_id)
        base_snapshot = session.get_one(InputSnapshot, base.input_snapshot_id)
        data = build_snapshot(session, event, include_invited=base_snapshot.include_invited)
        require_included_guests(data.content)

        included = {g["id"] for g in data.content["guests"]}
        known_tables = {t["id"] for t in data.content["tables"]}
        base_map = plan_assignment_map(session, base.id)

        moved: dict[str, str] = {}
        for guest_id, table_id in moves.items():
            guest_key, table_key = str(guest_id), str(table_id)
            if table_key not in known_tables:
                raise NotFoundError("VenueTable not found.")
            if guest_key not in included:
                raise DomainValidationError(
                    "Only guests included in the plan can be moved.",
                    details={"guest_id": guest_key},
                )
            moved[guest_key] = table_key

        assignments = {g: t for g, t in base_map.items() if g in included}
        assignments.update(moved)
        violations = validate_plan(data.content, assignments, lock_reference=base_map)
        if violations:
            raise DomainValidationError(
                "The edited plan violates hard constraints.",
                details={"violations": [v.as_dict() for v in violations]},
            )

        snapshot = store_snapshot(session, event, data)
        session.flush()
        plan = SeatingPlan(
            event_id=event.id,
            source=PlanSource.MANUAL,
            input_snapshot_id=snapshot.id,
            derived_from_plan_id=base.id,
            version_number=next_version_number(session, event.id),
        )
        session.add(plan)
        session.flush()
        for guest_key, table_key in sorted(assignments.items()):
            placement = PLACEMENT_MANUAL if guest_key in moved else PLACEMENT_CARRIED
            session.add(
                Assignment(
                    event_id=event.id,
                    plan_id=plan.id,
                    guest_id=uuid.UUID(guest_key),
                    table_id=uuid.UUID(table_key),
                    explanation={"placement": placement},
                )
            )
    return plan


def publish_plan(
    session: Session,
    ref: EventRef,
    expected_revision: int,
    plan_id: uuid.UUID,
    *,
    acknowledge_stale: bool = False,
) -> PlanPublication:
    """Make ``plan_id`` the event's official plan (D6, D27).

    Publishing a stale plan requires ``acknowledge_stale`` (OQ-9 proposed
    default); it is then recorded with ``plan_was_stale``.
    """
    with unit_of_work(session):
        # Resolve the event with the organizer filter first: a plan lookup alone
        # would answer differently for another organizer's event than for a
        # missing one. Revision and archived state are checked by the UPDATE.
        load_event(session, ref)
        # Plans and snapshots are immutable, so reading them before the lock is safe.
        plan = get_in_event(session, SeatingPlan, ref, plan_id)
        plan_revision = plan_input_revision(session, plan)

        result = session.execute(
            sa.update(Event)
            .where(
                Event.id == ref.event_id,
                Event.organizer_id == ref.organizer_id,
                Event.revision == expected_revision,
                Event.archived_at.is_(None),
                sa.or_(Event.input_revision == plan_revision, sa.literal(acknowledge_stale)),
            )
            .values({Event.revision: Event.revision + 1})
            .execution_options(synchronize_session=False)
        )
        if rowcount(result) != 1:
            raise_rejection(session, ref, expected_revision)
            raise ConflictError(
                "The plan is stale: the event's inputs changed after it was computed.",
                details={"reason": "stale_plan"},
            )

        event = load_event(session, ref)  # locked; values are stable
        latest = current_publication(session, event.id)
        publication = PlanPublication(
            event_id=event.id,
            plan_id=plan.id,
            sequence_number=(latest.sequence_number if latest else 0) + 1,
            event_revision=event.revision,
            event_input_revision=event.input_revision,
            plan_was_stale=plan_revision < event.input_revision,
            published_by_organizer_id=ref.organizer_id,
        )
        session.add(publication)
    return publication
