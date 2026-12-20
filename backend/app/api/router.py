"""Versioned API router.

``build_api_router`` returns a fresh router on each call, so no global router
object is mutated at import time and tests can build isolated applications.
Feature routers are included here as they are implemented.
"""

from fastapi import APIRouter

from app.api.errors import ERROR_RESPONSES
from app.api.routes.optimization_runs import build_optimization_runs_router
from app.api.routes.plans import build_plans_router


def build_api_router() -> APIRouter:
    """Build the router mounted at ``Settings.api_v1_prefix``."""
    router = APIRouter(responses=ERROR_RESPONSES)
    # Business feature routers are added here as they are implemented.
    router.include_router(build_optimization_runs_router())
    router.include_router(build_plans_router())
    # Operational health endpoints are mounted separately (see app.main).
    return router
