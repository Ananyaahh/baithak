"""FastAPI dependencies shared by routers.

The database session comes from the session factory stored on the running
application (``app.state.session_factory``), never from a global, so every
application instance, including test applications, uses its own database.
The same applies to the engine (``app.state.engine``).
"""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker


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
