"""``POST /events/{event_id}/optimization-runs`` (P3.3).

Thin: parse the request, build the ``EventRef`` from the path and the
organizer, call :func:`app.services.run_execution.execute_run`, serialize the
finalized run. The run creates candidate plans only; publishing is a separate,
explicit action (D6).
"""

import uuid
from http import HTTPStatus

from fastapi import APIRouter

from app.api.deps import AppSolverLimits, AppSolveSlots, DbSession, OrganizerId
from app.api.errors import ErrorResponse
from app.api.schemas.optimization_runs import OptimizationRunCreate, OptimizationRunOut
from app.services.events import EventRef
from app.services.run_execution import execute_run


def _error(description: str) -> dict[str, object]:
    return {"model": ErrorResponse, "description": description}


def build_optimization_runs_router() -> APIRouter:
    router = APIRouter(tags=["optimization runs"])

    @router.post(
        "/events/{event_id}/optimization-runs",
        status_code=HTTPStatus.CREATED,
        response_model=OptimizationRunOut,
        responses={
            HTTPStatus.UNAUTHORIZED: _error("No (valid) X-Baithak-Organizer-Id header."),
            HTTPStatus.NOT_FOUND: _error("No such event for this organizer."),
            HTTPStatus.CONFLICT: _error("Revision mismatch or archived event."),
            HTTPStatus.SERVICE_UNAVAILABLE: _error(
                "All solver slots are busy (solver_busy); see Retry-After."
            ),
        },
    )
    def create_optimization_run(
        event_id: uuid.UUID,
        body: OptimizationRunCreate,
        organizer_id: OrganizerId,
        session: DbSession,
        limits: AppSolverLimits,
        slots: AppSolveSlots,
    ) -> OptimizationRunOut:
        """Solve the event's current inputs and return the finalized run.

        A run that finishes (even INFEASIBLE, UNKNOWN or FAILED) is returned
        with 201: it is a stored record. A successful run stores one candidate
        plan; it is not published.
        """
        run = execute_run(
            session,
            EventRef(organizer_id=organizer_id, event_id=event_id),
            body.expected_revision,
            body.to_run_request(),
            limits=limits,
            slots=slots,
        )
        return OptimizationRunOut.from_run(run)

    return router
