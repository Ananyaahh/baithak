"""FastAPI application factory.

Run locally from the ``backend/`` directory (so that ``backend/.env`` is loaded)::

    .venv/bin/uvicorn app.main:create_app --factory --reload

There is deliberately no module-level ``app`` object: importing this module has
no side effects, and every caller (uvicorn, tests) builds its own application.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import Engine

from app import __version__
from app.api.errors import register_exception_handlers
from app.api.router import build_api_router
from app.api.routes.health import build_health_router
from app.core.config import Settings, check_local_organizer_header, get_settings
from app.core.logging import configure_logging
from app.db.session import build_engine, build_session_factory
from app.services.solver_limits import SolverLimits, SolveSlots

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None, *, engine: Engine | None = None) -> FastAPI:
    """Build a configured FastAPI application.

    ``settings`` is injectable for tests; by default it is loaded from the
    environment.

    ``engine`` is injectable for tests that need to share a database with the
    application (for example an in-memory SQLite engine the test also uses
    directly). An injected engine belongs to the caller and is not disposed on
    shutdown; an engine built here from ``settings.database_url`` is.
    """
    settings = settings or get_settings()
    # Settings validation already refuses this; checked again because startup
    # is the last point to stop a production process from trusting the header.
    try:
        check_local_organizer_header(settings)
    except ValueError as exc:
        raise RuntimeError(str(exc)) from None
    configure_logging(settings.log_level)

    owns_engine = engine is None
    if engine is None:
        engine = build_engine(settings.database_url.get_secret_value(), echo=settings.database_echo)
    app_engine = engine

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "Starting %s %s (environment=%s, database=%s)",
            settings.app_name,
            __version__,
            settings.environment.value,
            app_engine.url.render_as_string(hide_password=True),
        )
        try:
            yield
        finally:
            if owns_engine:
                app_engine.dispose()
            logger.info("Shutting down %s", settings.app_name)

    # debug is intentionally left False: Starlette's debug mode replaces the
    # JSON 500 handler with HTML tracebacks, breaking the error contract.
    app = FastAPI(title=settings.app_name, version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = app_engine
    app.state.session_factory = build_session_factory(app_engine)
    # Per-process solver limits and concurrent-solve slots (BR-LIM-3): one
    # instance per application, shared by every request it handles.
    app.state.solver_limits = SolverLimits.from_settings(settings)
    app.state.solve_slots = SolveSlots(app.state.solver_limits)

    register_exception_handlers(app)
    # Operational endpoints stay outside the versioned business API.
    app.include_router(build_health_router())
    app.include_router(build_api_router(), prefix=settings.api_v1_prefix)
    return app
