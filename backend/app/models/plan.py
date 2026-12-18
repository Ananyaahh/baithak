"""Seating plans, assignments and metrics (design §6.14 to §6.16).

All three are insert-only (design §10.1). Plans come from the solver
(``SOLVER``) or from a manual edit of a base plan (``MANUAL``, D16).
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import PlanSource, SolverStatus
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin
from app.models.types import JSONType, enum_type

if TYPE_CHECKING:
    from app.models.guest import Guest
    from app.models.optimization import InputSnapshot, OptimizationRun
    from app.models.venue import VenueTable


class SeatingPlan(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "seating_plans"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["event_id", "input_snapshot_id"],
            ["input_snapshots.event_id", "input_snapshots.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["event_id", "optimization_run_id"],
            ["optimization_runs.event_id", "optimization_runs.id"],
            ondelete="RESTRICT",
        ),
        # Self-reference to the base plan of a manual edit; not a table cycle.
        sa.ForeignKeyConstraint(
            ["event_id", "derived_from_plan_id"],
            ["seating_plans.event_id", "seating_plans.id"],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("event_id", "version_number"),
        sa.UniqueConstraint("optimization_run_id", "alternative_rank"),
        sa.UniqueConstraint("event_id", "id"),
        sa.CheckConstraint(
            "source <> 'SOLVER' OR (optimization_run_id IS NOT NULL"
            " AND alternative_rank IS NOT NULL AND solver_status IS NOT NULL"
            " AND objective_value IS NOT NULL AND derived_from_plan_id IS NULL)",
            name="source_solver",
        ),
        sa.CheckConstraint(
            "source <> 'MANUAL' OR (derived_from_plan_id IS NOT NULL"
            " AND optimization_run_id IS NULL AND alternative_rank IS NULL"
            " AND solver_status IS NULL AND objective_value IS NULL)",
            name="source_manual",
        ),
        sa.CheckConstraint("version_number >= 1", name="version_positive"),
        sa.CheckConstraint(
            "alternative_rank IS NULL OR alternative_rank BETWEEN 1 AND 3",
            name="alternative_rank_range",
        ),
        # A stored plan is always valid, so only these two statuses occur.
        sa.CheckConstraint(
            "solver_status IS NULL OR solver_status IN ('OPTIMAL', 'FEASIBLE')",
            name="plan_solver_status",
        ),
        sa.Index("ix_seating_plans_event_snapshot", "event_id", "input_snapshot_id"),
        sa.Index("ix_seating_plans_event_derived_from", "event_id", "derived_from_plan_id"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    source: Mapped[PlanSource] = mapped_column(enum_type(PlanSource, name="source", length=8))
    input_snapshot_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    optimization_run_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
    derived_from_plan_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
    version_number: Mapped[int]
    alternative_rank: Mapped[int | None] = mapped_column(sa.SmallInteger)
    solver_status: Mapped[SolverStatus | None] = mapped_column(
        enum_type(SolverStatus, name="solver_status", length=12)
    )
    objective_value: Mapped[float | None]

    input_snapshot: Mapped[InputSnapshot] = relationship(
        primaryjoin="InputSnapshot.id == foreign(SeatingPlan.input_snapshot_id)"
    )
    optimization_run: Mapped[OptimizationRun | None] = relationship(
        primaryjoin="OptimizationRun.id == foreign(SeatingPlan.optimization_run_id)",
        back_populates="plans",
    )
    derived_from: Mapped[SeatingPlan | None] = relationship(
        primaryjoin="SeatingPlan.id == foreign(SeatingPlan.derived_from_plan_id)",
        remote_side="SeatingPlan.id",
    )
    assignments: Mapped[list[Assignment]] = relationship(
        primaryjoin="SeatingPlan.id == foreign(Assignment.plan_id)",
        back_populates="plan",
        passive_deletes="all",
    )
    metrics: Mapped[list[PlanMetric]] = relationship(
        primaryjoin="SeatingPlan.id == foreign(PlanMetric.plan_id)",
        back_populates="plan",
        passive_deletes="all",
    )


class Assignment(UUIDPrimaryKeyMixin, Base):
    """One guest at one table in one plan. No own timestamp (design §4.2)."""

    __tablename__ = "assignments"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["event_id", "plan_id"],
            ["seating_plans.event_id", "seating_plans.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["event_id", "guest_id"], ["guests.event_id", "guests.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["event_id", "table_id"],
            ["venue_tables.event_id", "venue_tables.id"],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("plan_id", "guest_id"),
        sa.Index("ix_assignments_plan_table", "plan_id", "table_id"),
        sa.Index("ix_assignments_event_guest", "event_id", "guest_id"),
        sa.Index("ix_assignments_event_table", "event_id", "table_id"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    plan_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    guest_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    table_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    explanation: Mapped[dict[str, Any]] = mapped_column(JSONType)

    plan: Mapped[SeatingPlan] = relationship(
        primaryjoin="SeatingPlan.id == foreign(Assignment.plan_id)", back_populates="assignments"
    )
    guest: Mapped[Guest] = relationship(primaryjoin="Guest.id == foreign(Assignment.guest_id)")
    table: Mapped[VenueTable] = relationship(
        primaryjoin="VenueTable.id == foreign(Assignment.table_id)"
    )


class PlanMetric(UUIDPrimaryKeyMixin, Base):
    """One measured outcome of a plan. No own timestamp (design §4.2)."""

    __tablename__ = "plan_metrics"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["event_id", "plan_id"],
            ["seating_plans.event_id", "seating_plans.id"],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("plan_id", "metric_key"),
        sa.Index("ix_plan_metrics_event_plan", "event_id", "plan_id"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    plan_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    metric_key: Mapped[str] = mapped_column(sa.String(64))
    value: Mapped[float]
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONType)

    plan: Mapped[SeatingPlan] = relationship(
        primaryjoin="SeatingPlan.id == foreign(PlanMetric.plan_id)", back_populates="metrics"
    )
