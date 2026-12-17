"""Shared test fixtures.

Tests never read the developer's ``backend/.env`` or ``BAITHAK_*`` variables
from the shell: every test starts from a clean, explicit configuration.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine

from app.core.config import Environment, LogLevel, Settings, get_settings
from app.db.session import build_engine
from app.main import create_app


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """Run every test from an empty directory with no ``BAITHAK_*`` variables.

    ``.env`` is resolved against the working directory, so changing into an
    empty temporary directory guarantees a developer's ``backend/.env`` is
    never picked up by tests.
    """
    for name in list(os.environ):
        if name.startswith("BAITHAK_"):
            monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        environment=Environment.TEST,
        log_level=LogLevel.INFO,
        database_url=SecretStr("sqlite://"),  # in-memory; never touches a file
    )


@pytest.fixture
def engine() -> Iterator[Engine]:
    """A private in-memory SQLite engine (StaticPool, foreign keys on)."""
    test_engine = build_engine("sqlite://")
    yield test_engine
    test_engine.dispose()


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
