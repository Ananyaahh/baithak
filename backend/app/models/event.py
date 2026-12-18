"""Organizers and events (design §6.1, §6.2)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin
from app.models.types import UTCDateTime

if TYPE_CHECKING:
    from app.models.guest import Guest, Household
    from app.models.venue import Venue


class Organizer(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Owner of events. Authentication identity columns are pending OQ-8."""

    __tablename__ = "organizers"

    display_name: Mapped[str] = mapped_column(sa.String(200))

    events: Mapped[list[Event]] = relationship(back_populates="organizer", passive_deletes="all")


class Event(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Unit of isolation, revision tracking, archiving and publication.

    ``revision`` is the concurrency token for every event mutation;
    ``input_revision`` versions the optimization inputs (design §7).
    """

    __tablename__ = "events"
    __table_args__ = (
        # Target of the (organizer_id, event_id) FK from gamification_achievements.
        sa.UniqueConstraint("organizer_id", "id"),
        sa.CheckConstraint("revision >= 1", name="revision_positive"),
        sa.CheckConstraint(
            "input_revision >= 1 AND input_revision <= revision", name="input_revision_bounds"
        ),
    )

    organizer_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("organizers.id", ondelete="RESTRICT")
    )
    name: Mapped[str] = mapped_column(sa.String(200))
    starts_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    timezone: Mapped[str | None] = mapped_column(sa.String(64))
    is_winter_event: Mapped[bool] = mapped_column(default=False)
    challenges_enabled: Mapped[bool] = mapped_column(default=False)
    revision: Mapped[int] = mapped_column(default=1)
    input_revision: Mapped[int] = mapped_column(default=1)
    archived_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    organizer: Mapped[Organizer] = relationship(back_populates="events")
    venue: Mapped[Venue | None] = relationship(back_populates="event", passive_deletes="all")
    guests: Mapped[list[Guest]] = relationship(back_populates="event", passive_deletes="all")
    households: Mapped[list[Household]] = relationship(
        back_populates="event", passive_deletes="all"
    )
