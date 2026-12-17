"""Engine and session-factory construction.

These are plain factory functions with no module-level state. The caller owns
the returned engine and is responsible for disposing of it.
"""

from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

_IN_MEMORY_SQLITE_DATABASES = {None, "", ":memory:"}


def is_sqlite(url: str | URL) -> bool:
    return make_url(url).get_backend_name() == "sqlite"


def is_in_memory_sqlite(url: str | URL) -> bool:
    parsed = make_url(url)
    return parsed.get_backend_name() == "sqlite" and parsed.database in _IN_MEMORY_SQLITE_DATABASES


def _enable_sqlite_foreign_keys(dbapi_connection: Any, _connection_record: Any) -> None:
    # SQLite ignores FOREIGN KEY clauses unless this pragma is set, and the
    # setting is per connection, so it must run for every new DBAPI connection.
    _execute_pragma(dbapi_connection, "PRAGMA foreign_keys=ON")


def _disable_sqlite_foreign_keys(dbapi_connection: Any, _connection_record: Any) -> None:
    # Set explicitly rather than relying on SQLite's compile-time default,
    # which some builds change to ON.
    _execute_pragma(dbapi_connection, "PRAGMA foreign_keys=OFF")


def _execute_pragma(dbapi_connection: Any, statement: str) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute(statement)
    finally:
        cursor.close()


def build_engine(url: str | URL, *, echo: bool = False, sqlite_foreign_keys: bool = True) -> Engine:
    """Create an engine for ``url`` with Baithak's connection policies.

    SQLite specifics:

    * Foreign-key enforcement is switched on for every connection. Only the
      migration engine (``app.db.migration``) passes
      ``sqlite_foreign_keys=False``; application code must never do so.
    * ``check_same_thread=False`` because FastAPI runs sync endpoints in a
      thread pool; each session is still used by one thread at a time.
    * In-memory databases use ``StaticPool``: every connection to
      ``sqlite://`` would otherwise be a separate, empty database.
    """
    parsed = make_url(url)
    kwargs: dict[str, Any] = {}
    if is_sqlite(parsed):
        kwargs["connect_args"] = {"check_same_thread": False}
        if is_in_memory_sqlite(parsed):
            kwargs["poolclass"] = StaticPool
    else:
        kwargs["pool_pre_ping"] = True

    engine = create_engine(parsed, echo=echo, **kwargs)
    if is_sqlite(parsed):
        listener = (
            _enable_sqlite_foreign_keys if sqlite_foreign_keys else _disable_sqlite_foreign_keys
        )
        event.listen(engine, "connect", listener)
    return engine


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create the session factory used for one unit of work per request.

    ``expire_on_commit=False`` keeps loaded attributes readable after commit,
    so services can return committed objects for serialisation.
    """
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
