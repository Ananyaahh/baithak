"""FastAPI dependencies shared by routers.

The database session comes from the session factory stored on the running
application (``app.state.session_factory``), never from a global, so every
application instance, including test applications, uses its own database.
The same applies to the engine (``app.state.engine``), the solver limits
(``app.state.solver_limits``) and the concurrent-solve slots
(``app.state.solve_slots``): one instance per application, shared by all of
its requests.

The acting organizer comes from the ``X-Baithak-Organizer-Id`` header, only
when ``Settings.local_organizer_header_enabled`` is set. This is a LOCAL
DEVELOPMENT AND TESTING mechanism (OQ-21), not authentication (OQ-8): it
cannot be enabled in production.
"""

import uuid
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.exceptions import OrganizerContextError
from app.services.solver_limits import SolverLimits, SolveSlots

ORGANIZER_HEADER = "X-Baithak-Organizer-Id"


def get_engine(request: Request) -> Engine:
    """Return the engine owned by (or injected into) the current application."""
    engine: Engine = request.app.state.engine
    return engine


AppEngine = Annotated[Engine, Depends(get_engine)]


def get_db(request: Request) -> Iterator[Session]:
    """Yield one session per request.

    The session is always closed afterwards. If the request fails, any
    uncommitted work is rolled back. Committing is the responsibility of the
    service layer, which owns transaction boundaries.
    """
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    session = session_factory()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


DbSession = Annotated[Session, Depends(get_db)]


def get_settings_from_app(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_solver_limits(request: Request) -> SolverLimits:
    limits: SolverLimits = request.app.state.solver_limits
    return limits


def get_solve_slots(request: Request) -> SolveSlots:
    """The application's shared slots; never a new instance per request."""
    slots: SolveSlots = request.app.state.solve_slots
    return slots


AppSolverLimits = Annotated[SolverLimits, Depends(get_solver_limits)]
AppSolveSlots = Annotated[SolveSlots, Depends(get_solve_slots)]


def get_organizer_id(
    request: Request, settings: Annotated[Settings, Depends(get_settings_from_app)]
) -> uuid.UUID:
    """The acting organizer from the local-only header (OQ-21), or 401."""
    if not settings.local_organizer_header_enabled:
        raise OrganizerContextError(
            "The request does not identify an organizer.",
            details={"reason": "organizer_header_disabled"},
        )
    value = request.headers.get(ORGANIZER_HEADER)
    if value is None or not value.strip():
        raise OrganizerContextError(
            f"The {ORGANIZER_HEADER} header is required.",
            details={"reason": "missing_organizer_header"},
        )
    try:
        return uuid.UUID(value.strip())
    except ValueError:
        raise OrganizerContextError(
            f"The {ORGANIZER_HEADER} header must be a UUID.",
            details={"reason": "malformed_organizer_header"},
        ) from None


OrganizerId = Annotated[uuid.UUID, Depends(get_organizer_id)]
