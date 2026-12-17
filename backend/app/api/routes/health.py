"""Operational health endpoints, mounted outside the versioned business API.

* ``GET /health/live``  - liveness: the process is up. Never touches the database.
* ``GET /health/ready`` - readiness: the database answers ``SELECT 1`` on the
  application's own engine. 200 when ready, 503 when not.

Neither endpoint requires authentication, and neither response ever contains
database URLs, credentials or exception details.
"""

from http import HTTPStatus

from fastapi import APIRouter, Response

from app.api.deps import AppEngine
from app.schemas.health import LivenessResponse, ReadinessResponse
from app.services.health import is_database_available

HEALTH_PREFIX = "/health"


def build_health_router() -> APIRouter:
    """Build the health router (fresh per application, like ``build_api_router``)."""
    router = APIRouter(prefix=HEALTH_PREFIX, tags=["health"])

    @router.get(
        "/live",
        response_model=LivenessResponse,
        status_code=HTTPStatus.OK,
        summary="Liveness probe",
    )
    def live() -> LivenessResponse:
        return LivenessResponse(status="ok")

    @router.get(
        "/ready",
        response_model=ReadinessResponse,
        status_code=HTTPStatus.OK,
        summary="Readiness probe",
        responses={
            HTTPStatus.SERVICE_UNAVAILABLE: {
                "model": ReadinessResponse,
                "description": "The database is unavailable.",
            }
        },
    )
    def ready(engine: AppEngine, response: Response) -> ReadinessResponse:
        if is_database_available(engine):
            return ReadinessResponse(status="ready", database="connected")
        response.status_code = HTTPStatus.SERVICE_UNAVAILABLE
        return ReadinessResponse(status="not_ready", database="unavailable")

    return router
