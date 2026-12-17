"""``/health/live`` and ``/health/ready`` through real application instances.

"Database unavailable" is simulated with a SQLite file inside a directory that
does not exist: every connection attempt fails, and SQLite cannot silently
create a fresh database there (unlike a disposed in-memory engine, which would
reconnect to a new, empty, "healthy" database).
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event

from app.api.errors import INTERNAL_ERROR_MESSAGE
from app.core.config import Settings
from app.db.session import build_engine
from app.main import create_app
from app.schemas.health import LivenessResponse, ReadinessResponse

READY = {"status": "ready", "database": "connected"}
NOT_READY = {"status": "not_ready", "database": "unavailable"}


@dataclass
class DatabaseActivity:
    """Everything an engine was asked to do: pool checkouts and SQL statements."""

    checkouts: int = 0
    checkins: int = 0
    statements: list[str] = field(default_factory=list)


def _record_activity(engine: Engine) -> DatabaseActivity:
    activity = DatabaseActivity()

    def on_checkout(*_: Any) -> None:
        activity.checkouts += 1

    def on_checkin(*_: Any) -> None:
        activity.checkins += 1

    def on_execute(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        activity.statements.append(statement)

    event.listen(engine, "checkout", on_checkout)
    event.listen(engine, "checkin", on_checkin)
    event.listen(engine, "before_cursor_execute", on_execute)
    return activity


@pytest.fixture
def missing_dir(tmp_path: Path) -> Path:
    return tmp_path / "missing-dir"


@pytest.fixture
def unavailable_engine(missing_dir: Path) -> Iterator[Engine]:
    broken = build_engine(f"sqlite:///{missing_dir / 'nested' / 'db.sqlite'}")
    yield broken
    broken.dispose()


@pytest.fixture
def unavailable_client(settings: Settings, unavailable_engine: Engine) -> Iterator[TestClient]:
    with TestClient(create_app(settings, engine=unavailable_engine)) as test_client:
        yield test_client


def _client_for(settings: Settings, engine: Engine) -> TestClient:
    return TestClient(create_app(settings, engine=engine), raise_server_exceptions=False)


# --- liveness ------------------------------------------------------------------------------


def test_liveness_returns_ok(client: TestClient) -> None:
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    LivenessResponse.model_validate(response.json())


def test_liveness_does_not_touch_the_database(settings: Settings, engine: Engine) -> None:
    activity = _record_activity(engine)

    with _client_for(settings, engine) as client:
        for _ in range(3):
            assert client.get("/health/live").status_code == 200

    assert activity.checkouts == 0
    assert activity.statements == []


def test_liveness_succeeds_when_database_is_unavailable(
    unavailable_client: TestClient, unavailable_engine: Engine
) -> None:
    activity = _record_activity(unavailable_engine)

    response = unavailable_client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert activity.checkouts == 0


# --- readiness: available ------------------------------------------------------------------


def test_readiness_ready_when_database_available(client: TestClient) -> None:
    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == READY
    ReadinessResponse.model_validate(response.json())


def test_readiness_runs_one_select_1_on_one_connection(settings: Settings, engine: Engine) -> None:
    activity = _record_activity(engine)

    with _client_for(settings, engine) as client:
        assert client.get("/health/ready").status_code == 200

    assert activity.statements == ["SELECT 1"]
    assert activity.checkouts == activity.checkins == 1  # connection returned to the pool


# --- readiness: unavailable ----------------------------------------------------------------


def test_readiness_503_when_database_unavailable(
    unavailable_client: TestClient, missing_dir: Path
) -> None:
    response = unavailable_client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == NOT_READY
    ReadinessResponse.model_validate(response.json())
    # Genuinely unavailable: nothing was created behind the test's back.
    assert not missing_dir.exists()


def test_readiness_failure_does_not_leak_details(
    unavailable_client: TestClient, tmp_path: Path
) -> None:
    response = unavailable_client.get("/health/ready")

    body = response.text
    assert response.status_code == 503
    for fragment in (
        str(tmp_path),
        "missing-dir",
        "db.sqlite",
        "sqlite",
        "unable to open",
        "OperationalError",
        "Traceback",
    ):
        assert fragment not in body


def test_readiness_failure_does_not_leak_credentials(
    settings: Settings, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy.exc import OperationalError

    secret = "postgresql://baithak:s3cret@db.internal:5432/baithak"

    def connect(*_: Any, **__: Any) -> Any:
        raise OperationalError("SELECT 1", {}, Exception(f"could not connect to {secret}"))

    monkeypatch.setattr(engine, "connect", connect)

    with _client_for(settings, engine) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == NOT_READY
    assert "s3cret" not in response.text
    assert "db.internal" not in response.text


def test_readiness_recovers_without_restart(
    settings: Settings, unavailable_engine: Engine, missing_dir: Path
) -> None:
    with _client_for(settings, unavailable_engine) as client:
        assert client.get("/health/ready").status_code == 503

        (missing_dir / "nested").mkdir(parents=True)  # the database becomes reachable

        response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == READY


def test_programming_errors_are_not_reported_as_unavailable(
    settings: Settings, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def connect(*_: Any, **__: Any) -> Any:
        raise RuntimeError("bug in readiness path")

    monkeypatch.setattr(engine, "connect", connect)

    with _client_for(settings, engine) as client:
        response = client.get("/health/ready")

    assert response.status_code == 500
    assert response.json() == {
        "error": {"code": "internal_error", "message": INTERNAL_ERROR_MESSAGE, "details": {}}
    }
    assert "bug in readiness path" not in response.text


# --- application isolation -----------------------------------------------------------------


def test_readiness_uses_the_current_applications_engine(
    settings: Settings, engine: Engine, unavailable_engine: Engine
) -> None:
    healthy_activity = _record_activity(engine)
    broken_activity = _record_activity(unavailable_engine)

    with (
        _client_for(settings, engine) as healthy,
        _client_for(settings, unavailable_engine) as broken,
    ):
        assert healthy.get("/health/ready").status_code == 200
        assert healthy_activity.statements == ["SELECT 1"]
        assert broken_activity.checkouts == 0

        assert broken.get("/health/ready").status_code == 503
        assert healthy_activity.statements == ["SELECT 1"]  # unchanged by the other app

        # Interleave again: each app keeps reporting its own state.
        assert healthy.get("/health/ready").json() == READY
        assert broken.get("/health/ready").json() == NOT_READY


def test_owned_engine_is_used_and_disposed_on_shutdown(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(settings)
    activity = _record_activity(app.state.engine)
    disposed: list[bool] = []
    original_dispose = app.state.engine.dispose

    def dispose(*args: Any, **kwargs: Any) -> None:
        disposed.append(True)
        original_dispose(*args, **kwargs)

    monkeypatch.setattr(app.state.engine, "dispose", dispose)

    with TestClient(app) as client:
        assert client.get("/health/ready").json() == READY
        assert activity.statements == ["SELECT 1"]
        assert disposed == []
    assert disposed == [True]


# --- routing and regression ----------------------------------------------------------------


def test_health_routes_are_outside_the_versioned_api(client: TestClient) -> None:
    assert client.get("/api/v1/health/live").status_code == 404
    assert client.get("/api/v1/health/ready").status_code == 404


def test_health_routes_ignore_custom_api_prefix(settings: Settings) -> None:
    custom = settings.model_copy(update={"api_v1_prefix": "/v9"})

    with TestClient(create_app(custom)) as client:
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").status_code == 200
        assert client.get("/v9/health/live").status_code == 404


def test_error_envelope_still_applies_around_health_routes(client: TestClient) -> None:
    unknown = client.get("/health/unknown")
    wrong_method = client.post("/health/live")

    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "not_found"
    assert wrong_method.status_code == 405
    assert wrong_method.json()["error"]["code"] == "method_not_allowed"
    assert wrong_method.headers["allow"] == "GET"


def test_openapi_documents_health_endpoints(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()

    live = schema["paths"]["/health/live"]["get"]
    ready = schema["paths"]["/health/ready"]["get"]
    assert live["tags"] == ready["tags"] == ["health"]
    assert set(live["responses"]) == {"200"}
    live_ref = live["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    assert live_ref == "#/components/schemas/LivenessResponse"
    assert set(ready["responses"]) == {"200", "503"}
    for status in ("200", "503"):
        ref = ready["responses"][status]["content"]["application/json"]["schema"]["$ref"]
        assert ref == "#/components/schemas/ReadinessResponse"
    assert not any(path.startswith("/api/v1/health") for path in schema["paths"])


def test_health_endpoints_need_no_authentication(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()

    assert "security" not in schema["paths"]["/health/live"]["get"]
    assert "security" not in schema["paths"]["/health/ready"]["get"]
    assert "securitySchemes" not in schema.get("components", {})
