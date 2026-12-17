"""Connection policy and integrity checks for Alembic migrations.

Why migrations differ from the application on SQLite
----------------------------------------------------
SQLite cannot ALTER most table properties, so Alembic's batch mode rebuilds a
table: create a copy, copy the rows, ``DROP`` the original, rename the copy.
With ``PRAGMA foreign_keys=ON`` that ``DROP`` behaves like ``DELETE FROM``:
``ON DELETE CASCADE`` children are silently deleted and other references can
abort the migration. SQLite's documentation therefore recommends disabling
foreign keys during schema changes and checking integrity afterwards.

The migration engine, used only by ``alembic/env.py``:

1. sets ``PRAGMA foreign_keys=OFF`` on each connection, before any transaction
   (the pragma has no effect inside a transaction);
2. makes DDL transactional. The ``sqlite3`` driver normally runs DDL outside
   any transaction, so a failed check could leave a half-applied schema. Here
   the driver's implicit transaction handling is disabled and SQLAlchemy
   emits ``BEGIN`` explicitly, so the entire migration run, including the
   ``alembic_version`` update, commits or rolls back as one unit;
3. lets ``env.py`` run ``PRAGMA foreign_key_check`` after the migrations and
   before commit, raising ``ForeignKeyViolationError`` (and thus rolling back)
   if any row violates a foreign key.

Application connections are unaffected: they always enforce foreign keys.
Other databases (PostgreSQL) keep the standard engine; they enforce foreign
keys during DDL themselves and need none of this.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, Engine, event
from sqlalchemy.engine import URL

from app.db.session import build_engine, is_sqlite

MAX_REPORTED_VIOLATIONS = 20


@dataclass(frozen=True)
class ForeignKeyViolation:
    """One row reported by ``PRAGMA foreign_key_check``."""

    table: str
    rowid: int | None
    parent_table: str
    foreign_key_index: int

    def describe(self) -> str:
        row = f"rowid {self.rowid}" if self.rowid is not None else "a row (WITHOUT ROWID table)"
        return (
            f"{self.table} {row} references a missing row in {self.parent_table} "
            f"(foreign key #{self.foreign_key_index} of {self.table})"
        )


class MigrationIntegrityError(RuntimeError):
    """A migration was rolled back because it would break database integrity."""


class ForeignKeyViolationError(MigrationIntegrityError):
    """``PRAGMA foreign_key_check`` found rows violating foreign keys."""

    def __init__(self, violations: list[ForeignKeyViolation]) -> None:
        self.violations = violations
        lines = [v.describe() for v in violations[:MAX_REPORTED_VIOLATIONS]]
        hidden = len(violations) - len(lines)
        if hidden:
            lines.append(f"... and {hidden} more")
        super().__init__(
            f"Migration rolled back: PRAGMA foreign_key_check found {len(violations)} "
            "foreign-key violation(s):\n  - " + "\n  - ".join(lines)
        )


class ForeignKeysNotDisabledError(MigrationIntegrityError):
    """A SQLite migration connection unexpectedly enforces foreign keys."""


class MigrationSetupError(RuntimeError):
    """The migration environment is in a state in which migrations must not run."""


class ActiveTransactionError(MigrationSetupError):
    """The migration connection already had an open transaction before setup."""


def require_no_active_transaction(connection: Connection) -> None:
    """Refuse to configure Alembic on a connection that is already in a transaction.

    Alembic records at configure time whether the connection is already inside
    a transaction. If it is, Alembic treats that transaction as externally
    managed: ``context.begin_transaction()`` becomes a no-op and Alembic never
    commits. Our migration transaction would then not exist, and closing the
    connection would silently discard every migration while reporting success.

    ``Connection.in_transaction()`` only inspects state; it never starts a
    transaction itself.
    """
    if connection.in_transaction():
        raise ActiveTransactionError(
            "Cannot run migrations: the migration connection already has an active "
            "transaction before Alembic was configured. Alembic would treat it as "
            "externally managed and never commit, silently discarding the migrations. "
            "Do not execute statements on the connection before "
            "context.configure() in alembic/env.py."
        )


def _disable_driver_transaction_handling(dbapi_connection: Any, _record: Any) -> None:
    # Stop the sqlite3 driver from issuing its own BEGIN/COMMIT (it skips DDL);
    # SQLAlchemy's "begin" event below emits BEGIN for every transaction.
    dbapi_connection.isolation_level = None


def _emit_begin(connection: Connection) -> None:
    connection.exec_driver_sql("BEGIN")


def build_migration_engine(url: str | URL) -> Engine:
    """Build the engine Alembic uses for online migrations."""
    if not is_sqlite(url):
        return build_engine(url)  # PostgreSQL etc.: standard behaviour, unchanged

    engine = build_engine(url, sqlite_foreign_keys=False)
    event.listen(engine, "connect", _disable_driver_transaction_handling)
    event.listen(engine, "begin", _emit_begin)
    return engine


def require_sqlite_foreign_keys_disabled(connection: Connection) -> None:
    """Refuse to migrate SQLite if foreign keys are still enforced."""
    if connection.dialect.name != "sqlite":
        return
    enabled = connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one()
    if enabled:
        raise ForeignKeysNotDisabledError(
            "SQLite migration connection has PRAGMA foreign_keys=ON; refusing to migrate "
            "because table rebuilds could cascade-delete rows. Use build_migration_engine()."
        )


def find_sqlite_foreign_key_violations(connection: Connection) -> list[ForeignKeyViolation]:
    """Return every row violating a foreign key (SQLite only; empty otherwise)."""
    if connection.dialect.name != "sqlite":
        return []
    rows = connection.exec_driver_sql("PRAGMA foreign_key_check").all()
    return [
        ForeignKeyViolation(
            table=str(row[0]),
            rowid=None if row[1] is None else int(row[1]),
            parent_table=str(row[2]),
            foreign_key_index=int(row[3]),
        )
        for row in rows
    ]


def verify_sqlite_foreign_keys(connection: Connection) -> None:
    """Raise ``ForeignKeyViolationError`` if any foreign key is violated."""
    violations = find_sqlite_foreign_key_violations(connection)
    if violations:
        raise ForeignKeyViolationError(violations)
