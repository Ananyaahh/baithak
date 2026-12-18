"""Guests, households and memberships (design §6.6 to §6.8)."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import AttendanceStatus, GroupingRule
from app.models.mixins import CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.types import enum_type

if TYPE_CHECKING:
    from app.models.event import Event
    from app.models.preference import GuestPreference


class Guest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One person at one event, occupying one seat (D2, D19)."""

    __tablename__ = "guests"
    __table_args__ = (
        sa.UniqueConstraint("event_id", "id"),
        sa.Index("ix_guests_event_status", "event_id", "attendance_status"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("events.id", ondelete="RESTRICT"))
    full_name: Mapped[str] = mapped_column(sa.String(200))
    attendance_status: Mapped[AttendanceStatus] = mapped_column(
        enum_type(AttendanceStatus, name="attendance_status", length=16),
        default=AttendanceStatus.INVITED,
    )
    requires_accessible_seating: Mapped[bool] = mapped_column(default=False)

    event: Mapped[Event] = relationship(back_populates="guests")
    household_membership: Mapped[HouseholdMember | None] = relationship(
        primaryjoin="Guest.id == foreign(HouseholdMember.guest_id)",
        back_populates="guest",
        passive_deletes=True,
    )
    preferences: Mapped[list[GuestPreference]] = relationship(
        primaryjoin="Guest.id == foreign(GuestPreference.guest_id)",
        back_populates="guest",
        passive_deletes=True,
    )


class Household(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "households"
    __table_args__ = (sa.UniqueConstraint("event_id", "id"),)

    event_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("events.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(sa.String(200))
    grouping_rule: Mapped[GroupingRule] = mapped_column(
        enum_type(GroupingRule, name="grouping_rule", length=16), default=GroupingRule.NONE
    )

    event: Mapped[Event] = relationship(back_populates="households")
    members: Mapped[list[HouseholdMember]] = relationship(
        primaryjoin="Household.id == foreign(HouseholdMember.household_id)",
        back_populates="household",
        passive_deletes=True,
    )


class HouseholdMember(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """At most one membership per guest (D3), enforced by ``UQ(guest_id)``."""

    __tablename__ = "household_members"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["event_id", "household_id"],
            ["households.event_id", "households.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["event_id", "guest_id"], ["guests.event_id", "guests.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint("guest_id"),
        sa.Index("ix_household_members_event_household", "event_id", "household_id"),
        sa.Index("ix_household_members_event_guest", "event_id", "guest_id"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    household_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    guest_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)

    household: Mapped[Household] = relationship(
        primaryjoin="Household.id == foreign(HouseholdMember.household_id)",
        back_populates="members",
    )
    guest: Mapped[Guest] = relationship(
        primaryjoin="Guest.id == foreign(HouseholdMember.guest_id)",
        back_populates="household_membership",
    )
