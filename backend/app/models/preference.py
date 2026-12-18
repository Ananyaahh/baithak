"""Soft preferences (design §6.9; domain BR-SP-1…3)."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import PreferenceType
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin
from app.models.types import enum_type, partial_index

if TYPE_CHECKING:
    from app.models.guest import Guest
    from app.models.venue import Zone


class GuestPreference(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One typed soft preference. Companion preferences are directional."""

    __tablename__ = "guest_preferences"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["event_id", "guest_id"], ["guests.event_id", "guests.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["event_id", "zone_id"], ["zones.event_id", "zones.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["event_id", "companion_guest_id"],
            ["guests.event_id", "guests.id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "preference_type <> 'PREFERRED_ZONE' OR (zone_id IS NOT NULL"
            " AND companion_guest_id IS NULL AND warmth_sensitivity IS NULL)",
            name="shape_zone",
        ),
        sa.CheckConstraint(
            "preference_type <> 'COMPANION' OR (companion_guest_id IS NOT NULL"
            " AND zone_id IS NULL AND warmth_sensitivity IS NULL)",
            name="shape_companion",
        ),
        sa.CheckConstraint(
            "preference_type <> 'WARMTH_SENSITIVITY' OR (warmth_sensitivity IS NOT NULL"
            " AND zone_id IS NULL AND companion_guest_id IS NULL)",
            name="shape_warmth",
        ),
        sa.CheckConstraint(
            "companion_guest_id IS NULL OR companion_guest_id <> guest_id", name="not_self"
        ),
        sa.CheckConstraint(
            "warmth_sensitivity IS NULL OR warmth_sensitivity BETWEEN 1 AND 3",
            name="warmth_range",
        ),
        partial_index(
            "uqx_guest_preferences_one_zone",
            "guest_id",
            unique=True,
            where="preference_type = 'PREFERRED_ZONE'",
        ),
        partial_index(
            "uqx_guest_preferences_one_warmth",
            "guest_id",
            unique=True,
            where="preference_type = 'WARMTH_SENSITIVITY'",
        ),
        partial_index(
            "uqx_guest_preferences_companion_pair",
            "guest_id",
            "companion_guest_id",
            unique=True,
            where="preference_type = 'COMPANION'",
        ),
        sa.Index("ix_guest_preferences_event_guest", "event_id", "guest_id"),
        sa.Index("ix_guest_preferences_event_companion", "event_id", "companion_guest_id"),
        sa.Index("ix_guest_preferences_event_zone", "event_id", "zone_id"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    guest_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    preference_type: Mapped[PreferenceType] = mapped_column(
        enum_type(PreferenceType, name="preference_type", length=24)
    )
    zone_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
    companion_guest_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
    warmth_sensitivity: Mapped[int | None] = mapped_column(sa.SmallInteger)

    guest: Mapped[Guest] = relationship(
        primaryjoin="Guest.id == foreign(GuestPreference.guest_id)",
        back_populates="preferences",
    )
    companion: Mapped[Guest | None] = relationship(
        primaryjoin="Guest.id == foreign(GuestPreference.companion_guest_id)"
    )
    zone: Mapped[Zone | None] = relationship(
        primaryjoin="Zone.id == foreign(GuestPreference.zone_id)"
    )
