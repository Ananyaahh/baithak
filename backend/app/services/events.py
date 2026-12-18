"""Event scoping, revision control and event-level mutations.

Implements docs/database-design.md §5 and §7:

* Every event mutation names the organizer and the event (``EventRef``) and
  carries ``expected_revision``.
* The first statement of every mutation is a conditional ``UPDATE`` of the
  event row (the *guard*). It checks the organizer, the revision and the
  archived state, and takes the database write lock (SQLite) or the event row
  lock (PostgreSQL). All writers of one event are therefore serialized, and
  reads after the guard see a stable set of inputs.
* Configuration changes then *increment* ``revision``, plus ``input_revision``
  when an optimization input changed (BR-REV-3 to BR-REV-5). Optimization
  requests and manual edits only use the guard.
* Services own the transaction (``unit_of_work``): commit on success, rollback
  on any failure, with integrity errors reported as ``ConflictError`` without
  database details.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

import sqlalchemy as sa
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, DomainValidationError, NotFoundError
from app.models import Event, Organizer
from app.models.types import utcnow


@dataclass(frozen=True)
class EventRef:
    """The organizer making a request and the event it targets (design §5).

    How the organizer is identified before authentication exists is open
    (OQ-21); services only require the ID.
    """

    organizer_id: uuid.UUID
    event_id: uuid.UUID


@contextmanager
def unit_of_work(session: Session) -> Iterator[None]:
    """Commit the block's work, or roll all of it back.

    ``IntegrityError`` means the change conflicts with stored data (unique or
    foreign-key violation). It becomes a ``ConflictError``; the database
    message is never exposed.
    """
    try:
        yield
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ConflictError("The change conflicts with existing data.") from exc
    except BaseException:
        session.rollback()
        raise


def rowcount(result: sa.Result[Any]) -> int:
    return cast(CursorResult[Any], result).rowcount


def _event_filter(ref: EventRef) -> tuple[sa.ColumnElement[bool], ...]:
    return (Event.id == ref.event_id, Event.organizer_id == ref.organizer_id)


def _require_revision(expected_revision: int) -> None:
    if isinstance(expected_revision, bool) or not isinstance(expected_revision, int):
        raise DomainValidationError("expected_revision must be an integer.")
    if expected_revision < 1:
        raise DomainValidationError("expected_revision must be at least 1.")


def load_event(session: Session, ref: EventRef) -> Event:
    """Return the event as currently stored, scoped to the organizer, or 404."""
    event = session.execute(
        sa.select(Event).where(*_event_filter(ref)).execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if event is None:
        raise NotFoundError("Event not found.")
    return event


def raise_rejection(session: Session, ref: EventRef, expected_revision: int) -> Event:
    """Explain why a guarded statement matched no row.

    Raises for a missing event, an archived event or a revision mismatch.
    Returns the event if none of these apply, so callers with an extra
    condition (publication staleness) can report their own reason.
    """
    event = load_event(session, ref)
    if event.archived_at is not None:
        raise ConflictError("The event is archived and read-only.", details={"reason": "archived"})
    if event.revision != expected_revision:
        raise ConflictError(
            "The event was changed by another request.",
            details={"reason": "revision_mismatch", "current_revision": event.revision},
        )
    return event


def guard_event(session: Session, ref: EventRef, expected_revision: int) -> Event:
    """Check revision and archived state and lock the event; change nothing.

    Must be the first statement of the transaction.
    """
    _require_revision(expected_revision)
    result = session.execute(
        sa.update(Event)
        .where(
            *_event_filter(ref),
            Event.revision == expected_revision,
            Event.archived_at.is_(None),
        )
        .values({Event.revision: Event.revision})
        .execution_options(synchronize_session=False)
    )
    if rowcount(result) != 1:
        raise_rejection(session, ref, expected_revision)
    return load_event(session, ref)


def increment_revision(
    session: Session,
    ref: EventRef,
    *,
    input_change: bool,
    extra_values: dict[str, Any] | None = None,
) -> Event:
    """Increment ``revision`` (and ``input_revision`` if ``input_change``).

    Only valid after ``guard_event`` in the same transaction: the event row is
    already locked and checked, so no condition on the revision is needed.
    """
    values: dict[Any, Any] = {
        Event.revision: Event.revision + 1,
        Event.updated_at: utcnow(),
    }
    if input_change:
        values[Event.input_revision] = Event.input_revision + 1
    for key, value in (extra_values or {}).items():
        values[getattr(Event, key)] = value
    session.execute(
        sa.update(Event)
        .where(*_event_filter(ref))
        .values(values)
        .execution_options(synchronize_session=False)
    )
    return load_event(session, ref)


def lock_event_for_results(session: Session, ref: EventRef) -> bool:
    """Lock the event for an internal write that carries no client revision.

    Used to store optimization results (design §8.2, Tx 2). Returns ``False``
    if the event is archived; raises ``NotFoundError`` if it does not exist.
    """
    result = session.execute(
        sa.update(Event)
        .where(*_event_filter(ref), Event.archived_at.is_(None))
        .values({Event.revision: Event.revision})
        .execution_options(synchronize_session=False)
    )
    if rowcount(result) == 1:
        return True
    load_event(session, ref)  # raises NotFoundError for a missing event
    return False


# --- event-level mutations ---------------------------------------------------


def _require_name(value: str, field: str = "name") -> str:
    stripped = value.strip()
    if not stripped:
        raise DomainValidationError(f"{field} must not be empty.")
    return stripped


def create_event(
    session: Session,
    organizer_id: uuid.UUID,
    *,
    name: str,
    starts_at: datetime | None = None,
    timezone: str | None = None,
    is_winter_event: bool = False,
) -> Event:
    """Create an event at revision 1 / input revision 1 (the only unguarded write)."""
    with unit_of_work(session):
        if session.get(Organizer, organizer_id) is None:
            raise NotFoundError("Organizer not found.")
        event = Event(
            organizer_id=organizer_id,
            name=_require_name(name),
            starts_at=starts_at,
            timezone=timezone,
            is_winter_event=is_winter_event,
        )
        session.add(event)
    return event


def update_event_details(
    session: Session,
    ref: EventRef,
    expected_revision: int,
    *,
    name: str,
    starts_at: datetime | None,
    timezone: str | None,
    challenges_enabled: bool,
) -> Event:
    """Cosmetic event fields (BR-REV-5): increments ``revision`` only."""
    with unit_of_work(session):
        guard_event(session, ref, expected_revision)
        return increment_revision(
            session,
            ref,
            input_change=False,
            extra_values={
                "name": _require_name(name),
                "starts_at": starts_at,
                "timezone": timezone,
                "challenges_enabled": challenges_enabled,
            },
        )


def set_winter_event(
    session: Session, ref: EventRef, expected_revision: int, *, is_winter_event: bool
) -> Event:
    """The winter flag is an optimization input (BR-REV-4)."""
    with unit_of_work(session):
        event = guard_event(session, ref, expected_revision)
        changed = event.is_winter_event != is_winter_event
        return increment_revision(
            session,
            ref,
            input_change=changed,
            extra_values={"is_winter_event": is_winter_event},
        )


def archive_event(session: Session, ref: EventRef, expected_revision: int) -> Event:
    """Archive the event; afterwards it is read-only (D22, BR-ARC-1)."""
    with unit_of_work(session):
        guard_event(session, ref, expected_revision)
        return increment_revision(
            session, ref, input_change=False, extra_values={"archived_at": utcnow()}
        )
