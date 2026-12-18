"""Organizer-defined hard constraints (design §6.10; domain BR-HC-4, -6, -7).

Accessibility and required household grouping are hard constraints too, but
they are stored as attributes of guests, tables and households.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import ConstraintType
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin
from app.models.types import enum_type, partial_index

if TYPE_CHECKING:
    from app.models.guest import Guest
    from app.models.venue import VenueTable


class SeatingConstraint(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Keep-apart pairs are stored in canonical order: ``guest_id < other_guest_id``."""

    __tablename__ = "seating_constraints"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["event_id", "guest_id"], ["guests.event_id", "guests.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["event_id", "other_guest_id"], ["guests.event_id", "guests.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["event_id", "table_id"],
            ["venue_tables.event_id", "venue_tables.id"],
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "constraint_type <> 'KEEP_APART' OR (guest_id IS NOT NULL"
            " AND other_guest_id IS NOT NULL AND table_id IS NULL"
            " AND guest_id < other_guest_id)",
            name="shape_keep_apart",
        ),
        sa.CheckConstraint(
            "constraint_type <> 'PIN_TO_TABLE' OR (guest_id IS NOT NULL"
            " AND table_id IS NOT NULL AND other_guest_id IS NULL)",
            name="shape_pin",
        ),
        sa.CheckConstraint(
            "constraint_type <> 'LOCK_TABLE' OR (table_id IS NOT NULL"
            " AND guest_id IS NULL AND other_guest_id IS NULL)",
            name="shape_lock",
        ),
        partial_index(
            "uqx_seating_constraints_keep_apart_pair",
            "guest_id",
            "other_guest_id",
            unique=True,
            where="constraint_type = 'KEEP_APART'",
        ),
        partial_index(
            "uqx_seating_constraints_one_pin",
            "guest_id",
            unique=True,
            where="constraint_type = 'PIN_TO_TABLE'",
        ),
        partial_index(
            "uqx_seating_constraints_one_lock",
            "table_id",
            unique=True,
            where="constraint_type = 'LOCK_TABLE'",
        ),
        sa.Index("ix_seating_constraints_event_guest", "event_id", "guest_id"),
        sa.Index("ix_seating_constraints_event_other_guest", "event_id", "other_guest_id"),
        sa.Index("ix_seating_constraints_event_table", "event_id", "table_id"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    constraint_type: Mapped[ConstraintType] = mapped_column(
        enum_type(ConstraintType, name="constraint_type", length=16)
    )
    guest_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
    other_guest_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
    table_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)

    guest: Mapped[Guest | None] = relationship(
        primaryjoin="Guest.id == foreign(SeatingConstraint.guest_id)"
    )
    other_guest: Mapped[Guest | None] = relationship(
        primaryjoin="Guest.id == foreign(SeatingConstraint.other_guest_id)"
    )
    table: Mapped[VenueTable | None] = relationship(
        primaryjoin="VenueTable.id == foreign(SeatingConstraint.table_id)"
    )
