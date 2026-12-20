from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import ENV_FILE, Environment, LogLevel, Settings, get_settings


def test_defaults() -> None:
    settings = Settings(_env_file=None)

    assert settings.app_name == "Baithak API"
    assert settings.environment is Environment.LOCAL
    assert settings.log_level is LogLevel.INFO
    assert settings.api_v1_prefix == "/api/v1"


# --- .env resolution ---------------------------------------------------------
# The autouse fixture in conftest.py has already chdir'ed into an empty tmp_path.


def test_env_file_setting_is_relative_to_working_directory() -> None:
    configured = Settings.model_config.get("env_file")

    assert configured == ENV_FILE == ".env"
    assert not Path(str(configured)).is_absolute()


def test_env_file_in_working_directory_is_loaded(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("BAITHAK_APP_NAME=From Working Dir\n")

    assert Settings().app_name == "From Working Dir"


def test_working_directory_is_resolved_at_construction_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    for directory, name in ((first, "First"), (second, "Second")):
        directory.mkdir()
        (directory / ".env").write_text(f"BAITHAK_APP_NAME={name}\n")

    monkeypatch.chdir(first)
    assert Settings().app_name == "First"
    monkeypatch.chdir(second)
    assert Settings().app_name == "Second"


def test_env_file_outside_working_directory_is_not_loaded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Mirrors "repo root as cwd, .env inside backend/": only the cwd is searched.
    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / ".env").write_text("BAITHAK_APP_NAME=Should Not Load\n")
    monkeypatch.chdir(tmp_path)

    assert Settings().app_name == "Baithak API"


def test_missing_env_file_uses_defaults() -> None:
    settings = Settings()

    assert settings.app_name == "Baithak API"
    assert settings.environment is Environment.LOCAL


def test_production_configuration_from_environment_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # No .env anywhere: production must be fully configurable from variables.
    monkeypatch.setenv("BAITHAK_ENVIRONMENT", "production")
    monkeypatch.setenv("BAITHAK_LOG_LEVEL", "WARNING")
    monkeypatch.setenv("BAITHAK_APP_NAME", "Baithak")

    settings = Settings()

    assert settings.environment is Environment.PRODUCTION
    assert settings.log_level is LogLevel.WARNING
    assert settings.app_name == "Baithak"


def test_environment_variable_beats_working_directory_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".env").write_text("BAITHAK_LOG_LEVEL=WARNING\nBAITHAK_APP_NAME=From File\n")
    monkeypatch.setenv("BAITHAK_LOG_LEVEL", "ERROR")

    settings = Settings()

    assert settings.log_level is LogLevel.ERROR  # variable wins
    assert settings.app_name == "From File"  # file still fills the rest


def test_get_settings_reads_working_directory_env_file(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("BAITHAK_APP_NAME=Cached From File\n")

    assert get_settings().app_name == "Cached From File"


def test_environment_variables_override_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAITHAK_APP_NAME", "Baithak Staging")
    monkeypatch.setenv("BAITHAK_ENVIRONMENT", "Production")
    monkeypatch.setenv("BAITHAK_LOG_LEVEL", "debug")
    monkeypatch.setenv("BAITHAK_API_V1_PREFIX", "/v1")

    settings = Settings(_env_file=None)

    assert settings.app_name == "Baithak Staging"
    assert settings.environment is Environment.PRODUCTION
    assert settings.log_level is LogLevel.DEBUG
    assert settings.api_v1_prefix == "/v1"


def test_unprefixed_variables_are_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "ERROR")

    assert Settings(_env_file=None).log_level is LogLevel.INFO


def test_env_file_is_loaded(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("BAITHAK_LOG_LEVEL=WARNING\nBAITHAK_APP_NAME=From File\n")

    settings = Settings(_env_file=env_file)

    assert settings.log_level is LogLevel.WARNING
    assert settings.app_name == "From File"


def test_environment_variable_beats_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("BAITHAK_LOG_LEVEL=WARNING\n")
    monkeypatch.setenv("BAITHAK_LOG_LEVEL", "ERROR")

    assert Settings(_env_file=env_file).log_level is LogLevel.ERROR


def test_invalid_environment_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAITHAK_ENVIRONMENT", "staging")

    with pytest.raises(ValidationError, match="environment"):
        Settings(_env_file=None)


def test_invalid_log_level_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAITHAK_LOG_LEVEL", "verbose")

    with pytest.raises(ValidationError, match="log_level"):
        Settings(_env_file=None)


@pytest.mark.parametrize("prefix", ["api/v1", "/api/v1/", "/", ""])
def test_invalid_api_prefix_is_rejected(prefix: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAITHAK_API_V1_PREFIX", prefix)

    with pytest.raises(ValidationError, match="api_v1_prefix"):
        Settings(_env_file=None)


def test_settings_are_immutable() -> None:
    settings = Settings(_env_file=None)

    with pytest.raises(ValidationError):
        settings.app_name = "changed"  # type: ignore[misc]


def test_get_settings_is_cached_until_cleared() -> None:
    first = get_settings()
    assert get_settings() is first

    get_settings.cache_clear()
    assert get_settings() is not first


# --- database settings --------------------------------------------------------


def test_database_defaults() -> None:
    settings = Settings(_env_file=None)

    assert settings.database_url.get_secret_value() == "sqlite:///./db.sqlite3"
    assert settings.database_echo is False


def test_database_settings_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAITHAK_DATABASE_URL", "postgresql+psycopg://u:p@db:5432/baithak")
    monkeypatch.setenv("BAITHAK_DATABASE_ECHO", "true")

    settings = Settings(_env_file=None)

    assert settings.database_url.get_secret_value() == "postgresql+psycopg://u:p@db:5432/baithak"
    assert settings.database_echo is True


def test_database_url_is_hidden_from_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAITHAK_DATABASE_URL", "postgresql+psycopg://u:s3cret@db/baithak")

    settings = Settings(_env_file=None)

    assert "s3cret" not in repr(settings)
    assert "s3cret" not in str(settings.model_dump())


def test_invalid_database_url_is_rejected_without_echoing_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BAITHAK_DATABASE_URL", "not a url s3cret")

    with pytest.raises(ValidationError, match="database_url") as excinfo:
        Settings(_env_file=None)

    assert "s3cret" not in str(excinfo.value)


# --- solver and event-size limits (BR-LIM, D30; provisional values) -------------------------


def test_solver_limit_defaults() -> None:
    settings = Settings(_env_file=None)

    assert settings.solver_default_time_limit_seconds == 10.0
    assert settings.solver_max_time_limit_seconds == 30.0
    assert (settings.solver_default_workers, settings.solver_max_workers) == (1, 4)
    assert settings.solver_max_concurrent_solves == 2
    assert settings.max_guests_per_event == 200
    assert settings.max_tables_per_event == 50
    assert settings.max_table_capacity == 20
    assert settings.max_preferences_per_event == 400
    assert settings.max_constraints_per_event == 400


def test_solver_limits_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAITHAK_SOLVER_MAX_TIME_LIMIT_SECONDS", "45")
    monkeypatch.setenv("BAITHAK_SOLVER_MAX_CONCURRENT_SOLVES", "3")
    monkeypatch.setenv("BAITHAK_MAX_GUESTS_PER_EVENT", "500")

    settings = Settings(_env_file=None)

    assert settings.solver_max_time_limit_seconds == 45.0
    assert settings.solver_max_concurrent_solves == 3
    assert settings.max_guests_per_event == 500


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("SOLVER_DEFAULT_TIME_LIMIT_SECONDS", "0"),
        ("SOLVER_MAX_TIME_LIMIT_SECONDS", "-5"),
        ("SOLVER_MAX_TIME_LIMIT_SECONDS", "inf"),
        ("SOLVER_DEFAULT_WORKERS", "0"),
        ("SOLVER_MAX_WORKERS", "two"),
        ("SOLVER_MAX_CONCURRENT_SOLVES", "0"),
        ("MAX_GUESTS_PER_EVENT", "0"),
        ("MAX_TABLES_PER_EVENT", "-1"),
        ("MAX_TABLE_CAPACITY", "0"),
        ("MAX_PREFERENCES_PER_EVENT", "0"),
        ("MAX_CONSTRAINTS_PER_EVENT", "0"),
        # Defaults above maximums.
        ("SOLVER_DEFAULT_TIME_LIMIT_SECONDS", "31"),
        ("SOLVER_DEFAULT_WORKERS", "5"),
    ],
)
def test_invalid_solver_limits_are_rejected(
    name: str, value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(f"BAITHAK_{name}", value)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_local_organizer_header_is_disabled_by_default() -> None:
    assert Settings(_env_file=None).local_organizer_header_enabled is False


def test_local_organizer_header_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAITHAK_LOCAL_ORGANIZER_HEADER_ENABLED", "true")

    assert Settings(_env_file=None).local_organizer_header_enabled is True

    monkeypatch.setenv("BAITHAK_ENVIRONMENT", "production")
    with pytest.raises(ValidationError, match="must not be enabled in the production"):
        Settings(_env_file=None)
