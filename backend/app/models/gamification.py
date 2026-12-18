"""Awarded achievements (design §6.18, §14).

Only completed awards are stored; the catalogue lives in code and progress is
computed from recorded facts. There are no cross-organizer tables (D10).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import AchievementScope
from app.models.mixins import UUIDPrimaryKeyMixin
from app.models.types import JSONType, UTCDateTime, enum_type, partial_index, utcnow

if TYPE_CHECKING:
    from app.models.event import Event, Organizer


class GamificationAchievement(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "gamification_achievements"
    __table_args__ = (
        # An event challenge must belong to the event's own organizer.
        sa.ForeignKeyConstraint(
            ["organizer_id", "event_id"],
            ["events.organizer_id", "events.id"],
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "(scope = 'PERSONAL' AND event_id IS NULL)"
            " OR (scope = 'EVENT_CHALLENGE' AND event_id IS NOT NULL)",
            name="scope_event",
        ),
        # NULLs are distinct in unique constraints, so one-time awards need
        # two partial unique indexes.
        partial_index(
            "uqx_achievements_personal",
            "organizer_id",
            "achievement_key",
            unique=True,
            where="event_id IS NULL",
        ),
        partial_index(
            "uqx_achievements_event",
            "organizer_id",
            "event_id",
            "achievement_key",
            unique=True,
            where="event_id IS NOT NULL",
        ),
        # Not in the design's §15 inventory; the partial indexes above cannot
        # serve a plain organizer_id lookup, which the §4.5 FK-coverage rule
        # requires (reported as a documentation gap).
        sa.Index("ix_achievements_organizer", "organizer_id"),
    )

    organizer_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("organizers.id", ondelete="RESTRICT")
    )
    event_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
    scope: Mapped[AchievementScope] = mapped_column(
        enum_type(AchievementScope, name="scope", length=16)
    )
    achievement_key: Mapped[str] = mapped_column(sa.String(64))
    catalogue_version: Mapped[int]
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    awarded_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    organizer: Mapped[Organizer] = relationship()
    event: Mapped[Event | None] = relationship(
        primaryjoin="Event.id == foreign(GamificationAchievement.event_id)"
    )
