"""``is_database_available``: which failures mean "unavailable" and which propagate."""

import logging
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, event
from sqlalchemy.exc import (
    InterfaceError,
    OperationalError,
    ProgrammingError,
)
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app.db.session import build_engine
from app.services.health import CONNECTIVITY_CHECK_SQL, is_database_available

SECRET = "password=s3cret host=db.internal.example"


def _raise_on_connect(monkeypatch: pytest.MonkeyPatch, engine: Engine, exc: Exception) -> None:
    def connect(*_: Any, **__: Any) -> Any:
        raise exc

    monkeypatch.setattr(engine, "connect", connect)


def test_available_database_returns_true(engine: Engine) -> None:
    assert is_database_available(engine) is True


def test_runs_exactly_one_select_1(engine: Engine) -> None:
    statements: list[str] = []
    event.listen(
        engine, "before_cursor_execute", lambda conn, cur, stmt, *a: statements.append(stmt)
    )

    is_database_available(engine)

    assert statements == [CONNECTIVITY_CHECK_SQL] == ["SELECT 1"]


def test_connection_is_returned_to_pool(engine: Engine) -> None:
    events: list[str] = []
    event.listen(engine, "checkout", lambda *_: events.append("checkout"))
    event.listen(engine, "checkin", lambda *_: events.append("checkin"))

    is_database_available(engine)

    assert events == ["checkout", "checkin"]


def test_unopenable_database_returns_false(tmp_path: Path) -> None:
    # SQLite cannot create a file inside a directory that does not exist, so
    # this is a real, persistent connection failure (not a fresh empty DB).
    missing_dir = tmp_path / "missing-dir"
    unavailable = build_engine(f"sqlite:///{missing_dir / 'db.sqlite'}")
    try:
        assert is_database_available(unavailable) is False
        assert unavailable.pool.checkedout() == 0  # type: ignore[attr-defined]  # QueuePool
    finally:
        unavailable.dispose()
    assert not missing_dir.exists()


@pytest.mark.parametrize(
    "exc",
    [
        OperationalError("SELECT 1", {}, Exception(SECRET)),
        InterfaceError("SELECT 1", {}, Exception(SECRET)),
        PoolTimeoutError(SECRET),
    ],
    ids=["operational", "interface", "pool-timeout"],
)
def test_database_unavailability_errors_return_false(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, exc: Exception
) -> None:
    _raise_on_connect(monkeypatch, engine, exc)

    assert is_database_available(engine) is False


def test_failure_log_contains_only_the_exception_type(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _raise_on_connect(monkeypatch, engine, OperationalError("SELECT 1", {}, Exception(SECRET)))

    with caplog.at_level(logging.WARNING, logger="app.services.health"):
        is_database_available(engine)

    [record] = caplog.records
    assert record.levelno == logging.WARNING
    assert record.getMessage() == "Database connectivity check failed (OperationalError)"
    assert record.exc_info is None
    assert SECRET not in caplog.text


@pytest.mark.parametrize(
    "exc",
    [
        RuntimeError("bug"),
        AttributeError("bug"),
        ProgrammingError("SELECT 1", {}, Exception("syntax error")),
    ],
    ids=["runtime-error", "attribute-error", "programming-error"],
)
def test_unrelated_errors_are_not_swallowed(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, exc: Exception
) -> None:
    _raise_on_connect(monkeypatch, engine, exc)

    with pytest.raises(type(exc)):
        is_database_available(engine)
