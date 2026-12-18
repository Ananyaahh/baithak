"""Input snapshots, optimization runs and run baselines (design §6.11 to §6.13).

Snapshots and baselines are insert-only. A run is updated exactly once, from
``RUNNING`` to its final state (design §10.1).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import FailureCode, RunMode, RunStatus, SolverStatus, StabilityMode
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin
from app.models.types import JSONType, UTCDateTime, enum_type, utcnow

if TYPE_CHECKING:
    from app.models.plan import SeatingPlan


class InputSnapshot(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Canonical solver input at one input revision; IDs only, no names (design §4.4)."""

    __tablename__ = "input_snapshots"
    __table_args__ = (
        sa.UniqueConstraint("event_id", "id"),
        sa.Index("ix_input_snapshots_event_revision", "event_id", "input_revision"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("events.id", ondelete="RESTRICT"))
    input_revision: Mapped[int]
    include_invited: Mapped[bool]
    format_version: Mapped[int] = mapped_column(sa.SmallInteger)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONType)
    snapshot_hash: Mapped[str] = mapped_column(sa.CHAR(64))
    ignored_items: Mapped[list[dict[str, Any]]] = mapped_column(JSONType)


class OptimizationRun(UUIDPrimaryKeyMixin, Base):
    """One solver execution. ``solver_status`` is the status of the primary solve."""

    __tablename__ = "optimization_runs"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["event_id", "input_snapshot_id"],
            ["input_snapshots.event_id", "input_snapshots.id"],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("event_id", "id"),
        sa.CheckConstraint(
            "(mode = 'REPLAN' AND stability_mode IS NOT NULL)"
            " OR (mode <> 'REPLAN' AND stability_mode IS NULL)",
            name="mode_stability",
        ),
        # COALESCE: a NULL stability_mode must not make the CHECK evaluate to
        # NULL, which SQL treats as passing.
        sa.CheckConstraint(
            "(COALESCE(stability_mode, '') = 'MAX_MOVES' AND max_moves IS NOT NULL)"
            " OR (COALESCE(stability_mode, '') <> 'MAX_MOVES' AND max_moves IS NULL)",
            name="max_moves",
        ),
        sa.CheckConstraint("max_moves IS NULL OR max_moves >= 0", name="max_moves_non_negative"),
        sa.CheckConstraint(
            "requested_alternatives BETWEEN 1 AND 3", name="requested_alternatives_range"
        ),
        sa.CheckConstraint("time_limit_seconds > 0", name="time_limit_positive"),
        sa.CheckConstraint("num_workers >= 1", name="num_workers_positive"),
        sa.CheckConstraint(
            "status <> 'RUNNING' OR (solver_status IS NULL AND finished_at IS NULL"
            " AND failure_code IS NULL)",
            name="status_running",
        ),
        sa.CheckConstraint(
            "status <> 'SUCCEEDED' OR (solver_status IS NOT NULL AND finished_at IS NOT NULL"
            " AND failure_code IS NULL)",
            name="status_succeeded",
        ),
        sa.CheckConstraint(
            "status <> 'FAILED' OR (solver_status IS NULL AND failure_code IS NOT NULL"
            " AND finished_at IS NOT NULL)",
            name="status_failed",
        ),
        sa.Index("ix_optimization_runs_event_started", "event_id", "started_at"),
        sa.Index("ix_optimization_runs_event_snapshot", "event_id", "input_snapshot_id"),
        sa.Index("ix_optimization_runs_status", "status"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("events.id", ondelete="RESTRICT"))
    input_snapshot_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    mode: Mapped[RunMode] = mapped_column(enum_type(RunMode, name="mode", length=8))
    requested_alternatives: Mapped[int] = mapped_column(sa.SmallInteger)
    min_alternative_difference: Mapped[int | None]
    stability_mode: Mapped[StabilityMode | None] = mapped_column(
        enum_type(StabilityMode, name="stability_mode", length=20)
    )
    max_moves: Mapped[int | None]
    affected_guest_ids: Mapped[list[str] | None] = mapped_column(JSONType)
    objective_weights: Mapped[dict[str, Any]] = mapped_column(JSONType)
    time_limit_seconds: Mapped[float]
    random_seed: Mapped[int]
    num_workers: Mapped[int] = mapped_column(sa.SmallInteger)
    solver_version: Mapped[str] = mapped_column(sa.String(32))
    status: Mapped[RunStatus] = mapped_column(
        enum_type(RunStatus, name="status", length=12), default=RunStatus.RUNNING
    )
    solver_status: Mapped[SolverStatus | None] = mapped_column(
        enum_type(SolverStatus, name="solver_status", length=12)
    )
    best_objective: Mapped[float | None]
    best_bound: Mapped[float | None]
    wall_time_seconds: Mapped[float | None]
    diagnosis: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    failure_code: Mapped[FailureCode | None] = mapped_column(
        enum_type(FailureCode, name="failure_code", length=32)
    )
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    input_snapshot: Mapped[InputSnapshot] = relationship(
        primaryjoin="InputSnapshot.id == foreign(OptimizationRun.input_snapshot_id)"
    )
    plans: Mapped[list[SeatingPlan]] = relationship(
        primaryjoin="OptimizationRun.id == foreign(SeatingPlan.optimization_run_id)",
        back_populates="optimization_run",
        passive_deletes="all",
        order_by="SeatingPlan.alternative_rank",
    )
    baseline: Mapped[OptimizationRunBaseline | None] = relationship(
        primaryjoin="OptimizationRun.id == foreign(OptimizationRunBaseline.optimization_run_id)",
        back_populates="optimization_run",
        passive_deletes="all",
    )


class OptimizationRunBaseline(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """The baseline plan of a REPLAN run; a separate table avoids an FK cycle (D24)."""

    __tablename__ = "optimization_run_baselines"
    __table_args__ = (
        # Explicit names: the convention names would exceed PostgreSQL's
        # 63-byte identifier limit (design §15).
        sa.ForeignKeyConstraint(
            ["event_id", "optimization_run_id"],
            ["optimization_runs.event_id", "optimization_runs.id"],
            ondelete="RESTRICT",
            name="fk_run_baselines_run",
        ),
        sa.ForeignKeyConstraint(
            ["event_id", "baseline_plan_id"],
            ["seating_plans.event_id", "seating_plans.id"],
            ondelete="RESTRICT",
            name="fk_run_baselines_plan",
        ),
        sa.UniqueConstraint("optimization_run_id"),
        sa.Index("ix_run_baselines_event_plan", "event_id", "baseline_plan_id"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    optimization_run_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)
    baseline_plan_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid)

    optimization_run: Mapped[OptimizationRun] = relationship(
        primaryjoin="OptimizationRun.id == foreign(OptimizationRunBaseline.optimization_run_id)",
        back_populates="baseline",
    )
    baseline_plan: Mapped[SeatingPlan] = relationship(
        primaryjoin="SeatingPlan.id == foreign(OptimizationRunBaseline.baseline_plan_id)"
    )
