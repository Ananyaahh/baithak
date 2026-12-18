"""Append-only publication history (design §6.17, §11).

The current publication of an event is the row with the highest
``sequence_number``; no pointer is stored on ``events`` (no FK cycle, D24).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import UUIDPrimaryKeyMixin
from app.models.types import UTCDateTime, utcnow

if TYPE_CHECKING:
    from app.models.plan import SeatingPlan


class PlanPublication(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "plan_publications"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["event_id", "plan_id"],
            ["seating_plans.event_id", "seating_plans.id"],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("event_id", "sequence_number"),
        sa.CheckConstraint("sequence_number >= 1", name="sequence_positive"),
        sa.Index("ix_plan_publications_event_plan", "event_id", "plan_id"),
        # Not in the design's §15 inventory; required by its §4.5 rule that
        # every FK is covered by an index (reported as a documentation gap).
        sa.Index("ix_plan_publications_published_by", "published_by_organizer_id"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("events.id", ondelete="RESTRICT"))
    plan_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    sequence_number: Mapped[int]
    event_revision: Mapped[int]
    event_input_revision: Mapped[int]
    plan_was_stale: Mapped[bool]
    # Nullable until authentication exists (OQ-8).
    published_by_organizer_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("organizers.id", ondelete="RESTRICT")
    )
    published_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    plan: Mapped[SeatingPlan] = relationship(
        primaryjoin="SeatingPlan.id == foreign(PlanPublication.plan_id)"
    )
