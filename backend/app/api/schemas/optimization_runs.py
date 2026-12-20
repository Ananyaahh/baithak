"""Schemas of ``POST /events/{event_id}/optimization-runs`` (P3.3).

The request mirrors :class:`app.services.optimization_runs.RunRequest`; the
service layer still enforces every business rule (limits, supported options,
weights). The response is built only from persisted data: the run, its
snapshot reference, its baseline and its candidate plans with assignments and
metrics.
"""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt

from app.models import OptimizationRun, SeatingPlan
from app.models.enums import FailureCode, RunMode, RunStatus, SolverStatus, StabilityMode
from app.services.optimization_runs import RunRequest
from app.solver import SOLVER_VERSION


class OptimizationRunCreate(BaseModel):
    """An optimization request. ``expected_revision`` is the event revision the client saw."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "expected_revision": 12,
                    "mode": "INITIAL",
                    "random_seed": 7,
                    "objective_weights": {"preferred_zone": 10, "companion": 10},
                }
            ]
        },
    )

    expected_revision: StrictInt
    mode: RunMode
    random_seed: StrictInt
    objective_weights: dict[str, Any] = Field(
        default_factory=dict,
        description="Integer weights for preferred_zone, companion, stability; "
        "omitted keys use the defaults.",
    )
    time_limit_seconds: StrictFloat | StrictInt | None = None
    num_workers: StrictInt | None = None
    requested_alternatives: StrictInt = 1
    include_invited: bool = False
    stability_mode: StabilityMode | None = None
    max_moves: StrictInt | None = None
    min_alternative_difference: StrictInt | None = None

    def to_run_request(self) -> RunRequest:
        return RunRequest(
            mode=self.mode,
            objective_weights=self.objective_weights,
            random_seed=self.random_seed,
            # Recorded by the executor as the version that actually solves.
            solver_version=SOLVER_VERSION,
            time_limit_seconds=self.time_limit_seconds,
            num_workers=self.num_workers,
            requested_alternatives=self.requested_alternatives,
            include_invited=self.include_invited,
            stability_mode=self.stability_mode,
            max_moves=self.max_moves,
            min_alternative_difference=self.min_alternative_difference,
        )


class AssignmentOut(BaseModel):
    guest_id: uuid.UUID
    table_id: uuid.UUID


class PlanMetricOut(BaseModel):
    key: str
    value: float
    details: dict[str, Any] | None = Field(
        description="For objective.* metrics: the term's breakdown (counts, weight, IDs)."
    )


class CandidatePlanOut(BaseModel):
    """A stored candidate plan. It is never published by the run."""

    id: uuid.UUID
    version_number: int
    alternative_rank: int | None
    solver_status: SolverStatus | None
    objective_value: float | None
    assignments: list[AssignmentOut]
    metrics: list[PlanMetricOut]

    @classmethod
    def from_plan(cls, plan: SeatingPlan) -> "CandidatePlanOut":
        return cls(
            id=plan.id,
            version_number=plan.version_number,
            alternative_rank=plan.alternative_rank,
            solver_status=plan.solver_status,
            objective_value=plan.objective_value,
            assignments=[
                AssignmentOut(guest_id=a.guest_id, table_id=a.table_id)
                for a in sorted(plan.assignments, key=lambda a: str(a.guest_id))
            ],
            metrics=[
                PlanMetricOut(key=m.metric_key, value=m.value, details=m.details)
                for m in sorted(plan.metrics, key=lambda m: m.metric_key)
            ],
        )


class RunParametersOut(BaseModel):
    """The parameters recorded on the run (what the solve used)."""

    time_limit_seconds: float
    num_workers: int
    random_seed: int
    objective_weights: dict[str, Any]
    requested_alternatives: int
    stability_mode: StabilityMode | None
    max_moves: int | None
    min_alternative_difference: int | None
    include_invited: bool


class OptimizationRunOut(BaseModel):
    """A finalized optimization run and its candidate plans (0 or 1 at present)."""

    id: uuid.UUID
    event_id: uuid.UUID
    mode: RunMode
    status: RunStatus
    solver_status: SolverStatus | None
    failure_code: FailureCode | None
    input_snapshot_id: uuid.UUID
    input_revision: int
    baseline_plan_id: uuid.UUID | None
    solver_version: str
    parameters: RunParametersOut
    best_objective: float | None
    best_bound: float | None
    wall_time_seconds: float | None
    started_at: datetime
    finished_at: datetime | None
    plans: list[CandidatePlanOut]

    @classmethod
    def from_run(cls, run: OptimizationRun) -> "OptimizationRunOut":
        snapshot = run.input_snapshot
        return cls(
            id=run.id,
            event_id=run.event_id,
            mode=run.mode,
            status=run.status,
            solver_status=run.solver_status,
            failure_code=run.failure_code,
            input_snapshot_id=run.input_snapshot_id,
            input_revision=snapshot.input_revision,
            baseline_plan_id=run.baseline.baseline_plan_id if run.baseline else None,
            solver_version=run.solver_version,
            parameters=RunParametersOut(
                time_limit_seconds=run.time_limit_seconds,
                num_workers=run.num_workers,
                random_seed=run.random_seed,
                objective_weights=run.objective_weights,
                requested_alternatives=run.requested_alternatives,
                stability_mode=run.stability_mode,
                max_moves=run.max_moves,
                min_alternative_difference=run.min_alternative_difference,
                include_invited=snapshot.include_invited,
            ),
            best_objective=run.best_objective,
            best_bound=run.best_bound,
            wall_time_seconds=run.wall_time_seconds,
            started_at=run.started_at,
            finished_at=run.finished_at,
            plans=[CandidatePlanOut.from_plan(plan) for plan in run.plans],
        )
