"""Operational health checks."""

import logging

from sqlalchemy import Engine, text
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

logger = logging.getLogger(__name__)

# Failures that mean "the database cannot be reached or used right now":
#   OperationalError - cannot connect/open, connection lost, database locked, ...
#   InterfaceError   - the driver's connection object is unusable
#   PoolTimeoutError - no pooled connection became available in time
# Anything else (programming errors, misconfiguration such as an unknown
# dialect, bugs) is deliberately NOT caught and surfaces as a 500.
DATABASE_UNAVAILABLE_ERRORS: tuple[type[Exception], ...] = (
    OperationalError,
    InterfaceError,
    PoolTimeoutError,
)

CONNECTIVITY_CHECK_SQL = "SELECT 1"


def is_database_available(engine: Engine) -> bool:
    """Run ``SELECT 1`` on ``engine``; return whether the database answered.

    Uses the caller's engine and its pool; creates nothing. The connection is
    returned to the pool when the check finishes, whatever the outcome.
    """
    try:
        with engine.connect() as connection:
            connection.execute(text(CONNECTIVITY_CHECK_SQL)).scalar_one()
    except DATABASE_UNAVAILABLE_ERRORS as exc:
        # Log only the exception type: driver messages can contain hostnames,
        # file paths or connection parameters. Full detail is available at DEBUG.
        logger.warning("Database connectivity check failed (%s)", type(exc).__name__)
        logger.debug("Database connectivity check failure detail", exc_info=exc)
        return False
    return True
