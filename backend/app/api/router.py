"""Versioned API router.

``build_api_router`` returns a fresh router on each call, so no global router
object is mutated at import time and tests can build isolated applications.
Feature routers are included here as they are implemented.
"""

from fastapi import APIRouter

from app.api.errors import ERROR_RESPONSES


def build_api_router() -> APIRouter:
    """Build the router mounted at ``Settings.api_v1_prefix``."""
    router = APIRouter(responses=ERROR_RESPONSES)
    # Business feature routers are added here as they are implemented.
    # Operational health endpoints are mounted separately (see app.main).
    return router
