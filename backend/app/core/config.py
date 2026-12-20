"""Environment-driven application settings.

Values are read, in decreasing order of precedence, from:

1. Arguments passed to ``Settings(...)`` (used by tests).
2. Process environment variables prefixed with ``BAITHAK_``.
3. A ``.env`` file in the **current working directory**, if one exists.
4. The defaults declared below.

Conventions:

* Local development: start the backend from ``backend/`` so that
  ``backend/.env`` (git-ignored; copy it from ``.env.example``) is loaded.
* Production: configure everything through environment variables. No
  ``.env`` file is needed; a missing file is silently skipped.

The ``.env`` path is deliberately relative to the working directory and not to
this source file, so it behaves the same whether the package is installed in
editable mode or as a regular (non-editable) package, e.g. in a container.

Never put secrets in defaults. Secrets must come from the environment.
"""

from enum import StrEnum
from functools import lru_cache
from typing import Any

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

# Resolved against the current working directory each time Settings() is built.
ENV_FILE = ".env"


class Environment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    PRODUCTION = "production"


class LogLevel(StrEnum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class Settings(BaseSettings):
    """Application settings. Instances are immutable."""

    model_config = SettingsConfigDict(
        env_prefix="BAITHAK_",
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
        # Validation errors must never echo raw values: settings carry secrets
        # (e.g. the database password) and these errors end up in logs.
        hide_input_in_errors=True,
    )

    app_name: str = "Baithak API"
    environment: Environment = Environment.LOCAL
    log_level: LogLevel = LogLevel.INFO
    api_v1_prefix: str = "/api/v1"

    # SQLAlchemy URL. Stored as a secret because production URLs carry
    # credentials; read it with ``database_url.get_secret_value()``.
    # The default is a SQLite file relative to the working directory (run from
    # backend/ -> backend/db.sqlite3, which is git-ignored).
    database_url: SecretStr = SecretStr("sqlite:///./db.sqlite3")
    database_echo: bool = False

    # Solver and event-size limits (BR-LIM, D30). PROVISIONAL values until
    # benchmarks exist (OQ-18, OQ-19). Requests above a maximum are rejected,
    # never capped.
    solver_default_time_limit_seconds: float = Field(default=10.0, gt=0, allow_inf_nan=False)
    solver_max_time_limit_seconds: float = Field(default=30.0, gt=0, allow_inf_nan=False)
    solver_default_workers: int = Field(default=1, ge=1)
    solver_max_workers: int = Field(default=4, ge=1)
    solver_max_concurrent_solves: int = Field(default=2, ge=1)
    max_guests_per_event: int = Field(default=200, ge=1)
    max_tables_per_event: int = Field(default=50, ge=1)
    max_table_capacity: int = Field(default=20, ge=1)
    max_preferences_per_event: int = Field(default=400, ge=1)
    max_constraints_per_event: int = Field(default=400, ge=1)

    # LOCAL DEVELOPMENT AND TESTING ONLY - this is not authentication (OQ-8).
    # When enabled, the API takes the acting organizer from the
    # ``X-Baithak-Organizer-Id`` request header (decision on OQ-21). Anyone who
    # can reach the API can then act as any organizer, so it can never be
    # enabled in production.
    local_organizer_header_enabled: bool = False

    @field_validator("database_url")
    @classmethod
    def _validate_database_url(cls, value: SecretStr) -> SecretStr:
        try:
            make_url(value.get_secret_value())
        except ArgumentError:
            # Deliberately does not echo the value: it may contain a password.
            raise ValueError(
                "is not a valid SQLAlchemy URL, e.g. 'sqlite:///./db.sqlite3'"
            ) from None
        return value

    @field_validator("environment", mode="before")
    @classmethod
    def _normalise_environment(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalise_log_level(cls, value: Any) -> Any:
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("api_v1_prefix")
    @classmethod
    def _validate_prefix(cls, value: str) -> str:
        if not value.startswith("/") or value.endswith("/") or len(value) < 2:
            raise ValueError("must start with '/' and must not end with '/', e.g. '/api/v1'")
        return value

    @model_validator(mode="after")
    def _defaults_within_maximums(self) -> "Settings":
        if self.solver_default_time_limit_seconds > self.solver_max_time_limit_seconds:
            raise ValueError(
                "solver_default_time_limit_seconds must not exceed solver_max_time_limit_seconds"
            )
        if self.solver_default_workers > self.solver_max_workers:
            raise ValueError("solver_default_workers must not exceed solver_max_workers")
        check_local_organizer_header(self)
        return self


def check_local_organizer_header(settings: Settings) -> None:
    """Refuse the local organizer header in production (also checked at app startup)."""
    if settings.local_organizer_header_enabled and settings.environment is Environment.PRODUCTION:
        raise ValueError(
            "local_organizer_header_enabled must not be enabled in the production environment"
        )


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings, loaded once."""
    return Settings()
