import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import __version__
from app.core.config import Settings
from app.main import create_app


def test_create_app_uses_injected_settings(settings: Settings) -> None:
    app = create_app(settings)

    assert isinstance(app, FastAPI)
    assert app.title == settings.app_name
    assert app.version == __version__
    assert app.state.settings is settings
    assert app.debug is False


def test_create_app_defaults_to_environment_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAITHAK_APP_NAME", "From Environment")

    app = create_app()

    assert app.title == "From Environment"


def test_each_call_builds_an_independent_app(settings: Settings) -> None:
    assert create_app(settings) is not create_app(settings)


def test_version_comes_from_package_metadata() -> None:
    assert __version__ == "0.1.0"


def test_lifespan_logs_startup_and_shutdown(app: FastAPI, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="app.main"):
        with TestClient(app):
            started = [r.getMessage() for r in caplog.records]
        stopped = [r.getMessage() for r in caplog.records]

    assert any(
        m.startswith("Starting Baithak API 0.1.0 (environment=test, database=sqlite://)")
        for m in started
    )
    assert not any(m.startswith("Shutting down") for m in started)
    assert "Shutting down Baithak API" in stopped


def test_docs_and_openapi_are_served(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    schema = client.get("/openapi.json").json()
    assert schema["info"] == {"title": "Baithak API", "version": __version__}
