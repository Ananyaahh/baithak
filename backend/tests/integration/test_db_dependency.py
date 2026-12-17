"""App-scoped engine/session wiring and the ``get_db`` request dependency."""

from collections.abc import Iterator

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Column, Engine, Integer, MetaData, Table, func, insert, select, text
from sqlalchemy.orm import Session

from app.api.deps import DbSession
from app.core.config import Settings
from app.main import create_app

probe_metadata = MetaData()
item = Table("item", probe_metadata, Column("id", Integer, primary_key=True))

opened_sessions: list[Session] = []


def _probe_router() -> APIRouter:
    router = APIRouter(prefix="/db-probe")

    @router.get("/select-one")
    def select_one(session: DbSession) -> dict[str, int]:
        opened_sessions.append(session)
        return {"value": session.execute(text("SELECT 1")).scalar_one()}

    @router.post("/commit")
    def commit(session: DbSession) -> dict[str, str]:
        session.execute(insert(item).values(id=1))
        session.commit()
        return {"status": "committed"}

    @router.post("/fail-after-write")
    def fail_after_write(session: DbSession) -> None:
        opened_sessions.append(session)
        session.execute(insert(item).values(id=2))
        raise RuntimeError("boom after write")

    @router.post("/write-without-commit")
    def write_without_commit(session: DbSession) -> dict[str, str]:
        session.execute(insert(item).values(id=3))
        return {"status": "not committed"}

    return router


@pytest.fixture(autouse=True)
def _reset_sessions() -> Iterator[None]:
    opened_sessions.clear()
    yield
    opened_sessions.clear()


@pytest.fixture
def db_app(settings: Settings, engine: Engine) -> FastAPI:
    probe_metadata.create_all(engine)
    app = create_app(settings, engine=engine)
    app.include_router(_probe_router())
    return app


@pytest.fixture
def db_client(db_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(db_app, raise_server_exceptions=False) as client:
        yield client


def _count(engine: Engine) -> int:
    with engine.connect() as connection:
        value: int = connection.execute(select(func.count()).select_from(item)).scalar_one()
        return value


def test_app_state_holds_engine_and_session_factory(db_app: FastAPI, engine: Engine) -> None:
    assert db_app.state.engine is engine
    assert db_app.state.session_factory.kw["bind"] is engine


def test_get_db_yields_working_session_and_closes_it(db_client: TestClient) -> None:
    response = db_client.get("/db-probe/select-one")

    assert response.status_code == 200
    assert response.json() == {"value": 1}
    [session] = opened_sessions
    assert not session.in_transaction()  # closed: transaction released


def test_each_request_gets_a_new_session(db_client: TestClient) -> None:
    db_client.get("/db-probe/select-one")
    db_client.get("/db-probe/select-one")

    first, second = opened_sessions
    assert first is not second


def test_committed_work_is_persisted(db_client: TestClient, engine: Engine) -> None:
    assert db_client.post("/db-probe/commit").status_code == 200
    assert _count(engine) == 1


def test_failed_request_rolls_back(db_client: TestClient, engine: Engine) -> None:
    response = db_client.post("/db-probe/fail-after-write")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert _count(engine) == 0
    [session] = opened_sessions
    assert not session.in_transaction()


def test_uncommitted_work_is_discarded(db_client: TestClient, engine: Engine) -> None:
    assert db_client.post("/db-probe/write-without-commit").status_code == 200
    assert _count(engine) == 0


def test_apps_do_not_share_database_state(settings: Settings) -> None:
    first, second = create_app(settings), create_app(settings)

    assert first.state.engine is not second.state.engine
    with first.state.engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE only_in_first (id INTEGER)")
    with second.state.engine.connect() as connection:
        names = connection.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).scalars()
        assert "only_in_first" not in list(names)
    first.state.engine.dispose()
    second.state.engine.dispose()


def test_owned_engine_is_disposed_on_shutdown(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(settings)
    calls: list[bool] = []
    monkeypatch.setattr(app.state.engine, "dispose", lambda *a, **k: calls.append(True))

    with TestClient(app):
        assert calls == []
    assert calls == [True]


def test_injected_engine_is_not_disposed_on_shutdown(
    settings: Settings, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(settings, engine=engine)
    calls: list[bool] = []
    monkeypatch.setattr(engine, "dispose", lambda *a, **k: calls.append(True))

    with TestClient(app):
        pass
    assert calls == []


def test_engine_is_built_from_settings(settings: Settings) -> None:
    app = create_app(settings)
    try:
        assert app.state.engine.url.render_as_string(hide_password=False) == "sqlite://"
    finally:
        app.state.engine.dispose()
