"""Venue, zones and tables (design §6.3 to §6.5).

References between event-scoped rows use composite foreign keys
``(event_id, x_id) → target(event_id, id)`` so the database rejects
cross-event links (design §5). ORM relationships join on the ID column only;
services set ``event_id`` explicitly.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.event import Event


class Venue(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One venue per event (OQ-3 proposed default)."""

    __tablename__ = "venues"
    __table_args__ = (
        sa.UniqueConstraint("event_id"),
        sa.UniqueConstraint("event_id", "id"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("events.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(sa.String(200))

    event: Mapped[Event] = relationship(back_populates="venue")
    zones: Mapped[list[Zone]] = relationship(
        primaryjoin="Venue.id == foreign(Zone.venue_id)",
        back_populates="venue",
        passive_deletes="all",
    )
    tables: Mapped[list[VenueTable]] = relationship(
        primaryjoin="Venue.id == foreign(VenueTable.venue_id)",
        back_populates="venue",
        passive_deletes="all",
    )


class Zone(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "zones"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["event_id", "venue_id"], ["venues.event_id", "venues.id"], ondelete="RESTRICT"
        ),
        sa.UniqueConstraint("venue_id", "name"),
        sa.UniqueConstraint("event_id", "id"),
        sa.Index("ix_zones_event_venue", "event_id", "venue_id"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    venue_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    name: Mapped[str] = mapped_column(sa.String(100))

    venue: Mapped[Venue] = relationship(
        primaryjoin="Venue.id == foreign(Zone.venue_id)", back_populates="zones"
    )
    tables: Mapped[list[VenueTable]] = relationship(
        primaryjoin="Zone.id == foreign(VenueTable.zone_id)",
        back_populates="zone",
        passive_deletes="all",
    )


class VenueTable(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """The domain entity *Table*: a set of seats (D19). Warmth 0 = coldest (D18)."""

    __tablename__ = "venue_tables"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["event_id", "venue_id"], ["venues.event_id", "venues.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["event_id", "zone_id"], ["zones.event_id", "zones.id"], ondelete="RESTRICT"
        ),
        sa.UniqueConstraint("venue_id", "label"),
        sa.UniqueConstraint("event_id", "id"),
        sa.CheckConstraint("capacity > 0", name="capacity_positive"),
        sa.CheckConstraint("warmth_level BETWEEN 0 AND 3", name="warmth_range"),
        sa.Index("ix_venue_tables_event_venue", "event_id", "venue_id"),
        sa.Index("ix_venue_tables_event_zone", "event_id", "zone_id"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    venue_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    zone_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
    label: Mapped[str] = mapped_column(sa.String(50))
    capacity: Mapped[int]
    is_accessible: Mapped[bool] = mapped_column(default=False)
    warmth_level: Mapped[int] = mapped_column(sa.SmallInteger, default=0)
    is_active: Mapped[bool] = mapped_column(default=True)

    venue: Mapped[Venue] = relationship(
        primaryjoin="Venue.id == foreign(VenueTable.venue_id)", back_populates="tables"
    )
    zone: Mapped[Zone | None] = relationship(
        primaryjoin="Zone.id == foreign(VenueTable.zone_id)", back_populates="tables"
    )
