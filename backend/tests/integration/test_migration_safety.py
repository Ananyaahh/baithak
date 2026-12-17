"""SQLite foreign-key policy during migrations.

Each test builds a throwaway Alembic project under ``tmp_path`` that uses the
repository's real ``alembic/env.py`` and ``script.py.mako`` with temporary
revision files. No revisions are added to the repository.
"""

import shutil
import textwrap
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.config import Environment, Settings
from app.db import migration as db_migration
from app.db.migration import (
    MAX_REPORTED_VIOLATIONS,
    ForeignKeysNotDisabledError,
    ForeignKeyViolation,
    ForeignKeyViolationError,
    build_migration_engine,
    find_sqlite_foreign_key_violations,
    require_sqlite_foreign_keys_disabled,
)
from app.db.session import build_engine
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[2]

SCHEMA = """
op.create_table("parent", sa.Column("id", sa.Integer, primary_key=True))
op.create_table(
    "child",
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column(
        "parent_id",
        sa.Integer,
        sa.ForeignKey("parent.id", ondelete="CASCADE"),
        nullable=False,
    ),
)
op.create_table("probe", sa.Column("fk_enabled", sa.Integer))
bind = op.get_bind()
fk_enabled = bind.exec_driver_sql("PRAGMA foreign_keys").scalar_one()
bind.exec_driver_sql(f"INSERT INTO probe (fk_enabled) VALUES ({fk_enabled})")
bind.exec_driver_sql("INSERT INTO parent (id) VALUES (1)")
bind.exec_driver_sql("INSERT INTO child (id, parent_id) VALUES (1, 1), (2, 1)")
"""

REBUILD_PARENT = """
with op.batch_alter_table("parent", recreate="always") as batch:
    batch.add_column(sa.Column("name", sa.String(50)))
"""

ORPHAN_CHILD = """
op.get_bind().exec_driver_sql("INSERT INTO child (id, parent_id) VALUES (99, 999)")
"""


@dataclass
class MigrationProject:
    directory: Path
    url: str
    db_path: Path

    def add_revision(self, revision: str, down_revision: str | None, body: str) -> None:
        source = (
            f'"""Test revision {revision}."""\n'
            "import sqlalchemy as sa\n"
            "from alembic import op\n\n"
            f"revision = {revision!r}\n"
            f"down_revision = {down_revision!r}\n"
            "branch_labels = None\n"
            "depends_on = None\n\n\n"
            "def upgrade() -> None:\n"
            f"{textwrap.indent(textwrap.dedent(body).strip(), '    ')}\n\n\n"
            "def downgrade() -> None:\n"
            "    pass\n"
        )
        (self.directory / "versions" / f"{revision}.py").write_text(source)

    def config(self) -> Config:
        config = Config(str(BACKEND_DIR / "alembic.ini"))
        config.attributes["configure_logger"] = False
        config.set_main_option("script_location", str(self.directory))
        config.set_main_option("sqlalchemy.url", self.url)
        return config

    def upgrade(self, target: str = "head") -> None:
        command.upgrade(self.config(), target)

    def query(self, sql: str) -> list[Any]:
        engine = build_engine(self.url)
        try:
            with engine.connect() as connection:
                return list(connection.execute(text(sql)).all())
        finally:
            engine.dispose()

    def tables(self) -> set[str]:
        engine = build_engine(self.url)
        try:
            return set(inspect(engine).get_table_names())
        finally:
            engine.dispose()

    def current_revision(self) -> str | None:
        if "alembic_version" not in self.tables():
            return None
        rows = self.query("SELECT version_num FROM alembic_version")
        return str(rows[0][0]) if rows else None


@pytest.fixture
def project(tmp_path: Path) -> MigrationProject:
    directory = tmp_path / "migrations"
    (directory / "versions").mkdir(parents=True)
    shutil.copy(BACKEND_DIR / "alembic" / "env.py", directory / "env.py")
    shutil.copy(BACKEND_DIR / "alembic" / "script.py.mako", directory / "script.py.mako")
    db_path = tmp_path / "migrate.db"
    return MigrationProject(directory=directory, url=f"sqlite:///{db_path}", db_path=db_path)


@pytest.fixture
def disposals(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Engine]]:
    """Record every migration engine env.py disposes of."""
    disposed: list[Engine] = []
    original_build = db_migration.build_migration_engine

    def build_and_track(url: Any) -> Engine:
        engine = original_build(url)
        original_dispose = engine.dispose

        def dispose(*args: Any, **kwargs: Any) -> None:
            disposed.append(engine)
            original_dispose(*args, **kwargs)

        monkeypatch.setattr(engine, "dispose", dispose)
        return engine

    monkeypatch.setattr(db_migration, "build_migration_engine", build_and_track)
    yield disposed


def _pragma_foreign_keys(engine: Engine) -> int:
    with engine.connect() as connection:
        value: int = connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one()
        return value


# --- application connections keep enforcing foreign keys --------------------------------


def test_application_sqlite_connections_enforce_foreign_keys(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        environment=Environment.TEST,
        database_url=f"sqlite:///{tmp_path / 'app.db'}",  # type: ignore[arg-type]
    )
    app = create_app(settings)
    try:
        assert _pragma_foreign_keys(app.state.engine) == 1
    finally:
        app.state.engine.dispose()


def test_application_engine_enforces_foreign_keys_after_migration(
    project: MigrationProject,
) -> None:
    project.add_revision("0001", None, SCHEMA)
    project.upgrade()

    engine = build_engine(project.url)
    try:
        assert _pragma_foreign_keys(engine) == 1
        with (
            pytest.raises(IntegrityError, match="FOREIGN KEY constraint failed"),
            engine.begin() as connection,
        ):
            connection.exec_driver_sql("INSERT INTO child (id, parent_id) VALUES (50, 404)")
    finally:
        engine.dispose()


# --- migration connections -------------------------------------------------------------


def test_migration_engine_disables_foreign_keys(tmp_path: Path) -> None:
    engine = build_migration_engine(f"sqlite:///{tmp_path / 'm.db'}")
    try:
        assert _pragma_foreign_keys(engine) == 0
    finally:
        engine.dispose()


def test_foreign_keys_are_disabled_while_migrations_run(project: MigrationProject) -> None:
    project.add_revision("0001", None, SCHEMA)

    project.upgrade()

    # The revision itself recorded PRAGMA foreign_keys from inside the migration.
    assert project.query("SELECT fk_enabled FROM probe") == [(0,)]


def test_table_rebuild_keeps_cascade_children(project: MigrationProject) -> None:
    project.add_revision("0001", None, SCHEMA)
    project.add_revision("0002", "0001", REBUILD_PARENT)

    project.upgrade()

    assert project.query("SELECT id FROM child ORDER BY id") == [(1,), (2,)]
    assert project.current_revision() == "0002"


def test_cascade_hazard_that_the_policy_prevents(project: MigrationProject) -> None:
    # Why migrations disable foreign keys: with enforcement on, dropping the
    # parent table (as a batch rebuild does) silently deletes cascade children.
    project.add_revision("0001", None, SCHEMA)
    project.upgrade()

    engine = build_engine(project.url)  # application policy: foreign keys ON
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("DROP TABLE parent")
        with engine.connect() as connection:
            remaining = connection.exec_driver_sql("SELECT COUNT(*) FROM child").scalar_one()
        assert remaining == 0
    finally:
        engine.dispose()


def test_migration_refuses_to_run_with_foreign_keys_enabled(
    project: MigrationProject, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.add_revision("0001", None, SCHEMA)
    monkeypatch.setattr(db_migration, "build_migration_engine", lambda url: build_engine(url))

    with pytest.raises(ForeignKeysNotDisabledError, match="foreign_keys=ON"):
        project.upgrade()

    assert project.current_revision() is None


# --- validation after migration ------------------------------------------------------------


def test_foreign_key_check_runs_after_migrations(
    project: MigrationProject, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.add_revision("0001", None, SCHEMA)
    events: list[tuple[str, set[str]]] = []

    def tables_of(connection: Connection) -> set[str]:
        return set(inspect(connection).get_table_names())

    def wrap(name: str, function: Callable[[Connection], None]) -> Callable[[Connection], None]:
        def wrapper(connection: Connection) -> None:
            events.append((name, tables_of(connection)))
            function(connection)

        return wrapper

    monkeypatch.setattr(
        db_migration,
        "require_sqlite_foreign_keys_disabled",
        wrap("require", db_migration.require_sqlite_foreign_keys_disabled),
    )
    monkeypatch.setattr(
        db_migration,
        "verify_sqlite_foreign_keys",
        wrap("verify", db_migration.verify_sqlite_foreign_keys),
    )

    project.upgrade()

    assert [name for name, _ in events] == ["require", "verify"]
    assert "child" not in events[0][1]  # precondition checked before migrating
    assert {"parent", "child", "probe"} <= events[1][1]  # check ran after migrating


def test_violation_fails_migration_and_rolls_it_back(project: MigrationProject) -> None:
    project.add_revision("0001", None, SCHEMA)
    project.add_revision("0002", "0001", ORPHAN_CHILD)
    project.upgrade("0001")

    with pytest.raises(ForeignKeyViolationError) as excinfo:
        project.upgrade()

    message = str(excinfo.value)
    assert "Migration rolled back" in message
    assert "1 foreign-key violation(s)" in message
    assert "child rowid 99 references a missing row in parent" in message
    assert excinfo.value.violations == [
        ForeignKeyViolation(table="child", rowid=99, parent_table="parent", foreign_key_index=0)
    ]
    # Rolled back: orphan row gone and the version stamp not advanced.
    assert project.query("SELECT id FROM child ORDER BY id") == [(1,), (2,)]
    assert project.current_revision() == "0001"


def test_violation_rolls_back_schema_changes_too(project: MigrationProject) -> None:
    # Schema and bad data in one run: DDL is transactional, so nothing remains.
    project.add_revision("0001", None, SCHEMA)
    project.add_revision("0002", "0001", ORPHAN_CHILD)

    with pytest.raises(ForeignKeyViolationError):
        project.upgrade()

    assert project.tables() <= {"alembic_version"}
    assert project.current_revision() is None


# --- engine disposal -------------------------------------------------------------------


def test_migration_engine_disposed_after_success(
    project: MigrationProject, disposals: list[Engine]
) -> None:
    project.add_revision("0001", None, SCHEMA)

    project.upgrade()

    assert len(disposals) == 1


def test_migration_engine_disposed_after_failure(
    project: MigrationProject, disposals: list[Engine]
) -> None:
    project.add_revision("0001", None, SCHEMA)
    project.add_revision("0002", "0001", ORPHAN_CHILD)

    with pytest.raises(ForeignKeyViolationError):
        project.upgrade()

    assert len(disposals) == 1


def test_migration_engine_disposed_when_a_revision_raises(
    project: MigrationProject, disposals: list[Engine]
) -> None:
    project.add_revision("0001", None, 'raise RuntimeError("revision failed")')

    with pytest.raises(RuntimeError, match="revision failed"):
        project.upgrade()

    assert len(disposals) == 1


# --- connection must not already be in a transaction ------------------------------------


def test_migration_rejected_if_connection_already_in_transaction(
    project: MigrationProject, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The revision leaves a marker outside the database, so "did not run" cannot
    # be masked by a database rollback.
    marker = tmp_path / "revision-ran.marker"
    project.add_revision(
        "0001",
        None,
        f"import pathlib\npathlib.Path({str(marker)!r}).write_text('ran')\n" + SCHEMA,
    )

    opened: list[Connection] = []
    disposed: list[Engine] = []
    original_build = db_migration.build_migration_engine

    def build_with_active_transaction(url: Any) -> Engine:
        engine = original_build(url)
        original_connect, original_dispose = engine.connect, engine.dispose

        def connect() -> Connection:
            connection = original_connect()
            connection.begin()  # simulate a transaction opened before configure
            opened.append(connection)
            return connection

        def dispose(*args: Any, **kwargs: Any) -> None:
            disposed.append(engine)
            original_dispose(*args, **kwargs)

        monkeypatch.setattr(engine, "connect", connect)
        monkeypatch.setattr(engine, "dispose", dispose)
        return engine

    monkeypatch.setattr(db_migration, "build_migration_engine", build_with_active_transaction)

    with pytest.raises(
        db_migration.ActiveTransactionError, match="already has an active transaction"
    ):
        project.upgrade()

    assert not marker.exists()  # no revision code executed
    assert project.tables() == set()  # nothing created, not even alembic_version
    assert project.current_revision() is None
    [connection] = opened
    assert connection.closed
    assert len(disposed) == 1


def test_fresh_connection_passes_active_transaction_guard(tmp_path: Path) -> None:
    engine = build_migration_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    try:
        with engine.connect() as connection:
            db_migration.require_no_active_transaction(connection)
            assert not connection.in_transaction()  # the check itself never begins one
    finally:
        engine.dispose()


# --- non-SQLite behaviour is unchanged --------------------------------------------------


def test_non_sqlite_uses_standard_engine_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[Any, dict[str, Any]]] = []
    sentinel = object()

    def fake_build_engine(url: Any, **kwargs: Any) -> Any:
        calls.append((url, kwargs))
        return sentinel  # event.listen() on this would fail: proves none are attached

    monkeypatch.setattr(db_migration, "build_engine", fake_build_engine)
    url = "postgresql+psycopg://user:pw@db.example:5432/baithak"

    assert build_migration_engine(url) is sentinel
    assert calls == [(url, {})]


class _NonSqliteConnection:
    class dialect:
        name = "postgresql"

    def exec_driver_sql(self, *_: Any) -> Any:
        raise AssertionError("SQLite pragmas must not run on other databases")


def test_sqlite_checks_are_skipped_for_other_databases() -> None:
    connection: Any = _NonSqliteConnection()

    require_sqlite_foreign_keys_disabled(connection)
    assert find_sqlite_foreign_key_violations(connection) == []
    db_migration.verify_sqlite_foreign_keys(connection)


# --- error reporting ---------------------------------------------------------------------


def test_violation_report_is_truncated() -> None:
    violations = [
        ForeignKeyViolation(table="child", rowid=i, parent_table="parent", foreign_key_index=0)
        for i in range(MAX_REPORTED_VIOLATIONS + 5)
    ]

    message = str(ForeignKeyViolationError(violations))

    assert f"found {MAX_REPORTED_VIOLATIONS + 5} foreign-key violation(s)" in message
    assert message.count("\n  - child rowid") == MAX_REPORTED_VIOLATIONS
    assert "... and 5 more" in message


def test_violation_without_rowid_is_described() -> None:
    violation = ForeignKeyViolation(
        table="link", rowid=None, parent_table="node", foreign_key_index=1
    )

    assert violation.describe() == (
        "link a row (WITHOUT ROWID table) references a missing row in node (foreign key #1 of link)"
    )
