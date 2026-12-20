"""Schemas of the plan and publication endpoints (P3.4).

Built only from persisted data (``PlanDetails``, ``PlanPublication``); staleness
and the current-publication flag are computed when the plan is read.
"""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from app.api.schemas.optimization_runs import AssignmentOut, PlanMetricOut
from app.models import PlanPublication
from app.models.enums import PlanSource, SolverStatus
from app.services.plans import PlanDetails


class PlanAssignmentOut(AssignmentOut):
    explanation: dict[str, Any] = Field(
        description='How the guest was placed, e.g. {"placement": "SOLVER"}.'
    )


class PlanOut(BaseModel):
    """A complete stored plan. ``is_stale`` and ``is_current_publication`` are as of the read."""

    id: uuid.UUID
    event_id: uuid.UUID
    source: PlanSource
    version_number: int
    input_snapshot_id: uuid.UUID
    input_revision: int
    is_stale: bool
    is_current_publication: bool
    optimization_run_id: uuid.UUID | None
    alternative_rank: int | None
    solver_status: SolverStatus | None
    objective_value: float | None
    derived_from_plan_id: uuid.UUID | None
    created_at: datetime
    assignments: list[PlanAssignmentOut]
    metrics: list[PlanMetricOut]

    @classmethod
    def from_details(cls, details: PlanDetails) -> "PlanOut":
        plan = details.plan
        return cls(
            id=plan.id,
            event_id=plan.event_id,
            source=plan.source,
            version_number=plan.version_number,
            input_snapshot_id=plan.input_snapshot_id,
            input_revision=details.input_revision,
            is_stale=details.is_stale,
            is_current_publication=details.is_current_publication,
            optimization_run_id=plan.optimization_run_id,
            alternative_rank=plan.alternative_rank,
            solver_status=plan.solver_status,
            objective_value=plan.objective_value,
            derived_from_plan_id=plan.derived_from_plan_id,
            created_at=plan.created_at,
            assignments=[
                PlanAssignmentOut(
                    guest_id=a.guest_id, table_id=a.table_id, explanation=a.explanation
                )
                for a in details.assignments
            ],
            metrics=[
                PlanMetricOut(key=m.metric_key, value=m.value, details=m.details)
                for m in details.metrics
            ],
        )


class PublicationMetaOut(BaseModel):
    """One publication record. ``event_revision`` is the event revision it produced."""

    id: uuid.UUID
    plan_id: uuid.UUID
    sequence_number: int
    published_at: datetime
    event_revision: int
    event_input_revision: int
    plan_was_stale: bool
    published_by_organizer_id: uuid.UUID | None

    @classmethod
    def from_publication(cls, publication: PlanPublication) -> "PublicationMetaOut":
        return cls(
            id=publication.id,
            plan_id=publication.plan_id,
            sequence_number=publication.sequence_number,
            published_at=publication.published_at,
            event_revision=publication.event_revision,
            event_input_revision=publication.event_input_revision,
            plan_was_stale=publication.plan_was_stale,
            published_by_organizer_id=publication.published_by_organizer_id,
        )


class PublicationOut(BaseModel):
    publication: PublicationMetaOut
    plan: PlanOut


class PublicationCreate(BaseModel):
    """Publish one stored plan of the event (D6). Stale plans need ``acknowledge_stale``."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "expected_revision": 7,
                    "plan_id": "7e6d5c4b-3a29-4180-9f7e-6d5c4b3a2918",
                    "acknowledge_stale": False,
                }
            ]
        },
    )

    expected_revision: StrictInt
    plan_id: uuid.UUID
    acknowledge_stale: StrictBool = False
