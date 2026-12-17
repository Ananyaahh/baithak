"""Engine, connection policy, session and metadata behaviour.

Tables used here are defined on a private ``MetaData``, never on
``Base.metadata``: no domain models exist yet and tests must not add any.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import (
    Column,
    Engine,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    insert,
    select,
    text,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.db.base import NAMING_CONVENTION, Base
from app.db.session import (
    build_engine,
    build_session_factory,
    is_in_memory_sqlite,
    is_sqlite,
)

test_metadata = MetaData(naming_convention=NAMING_CONVENTION)
parent = Table(
    "parent",
    test_metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String(50), nullable=False),
    UniqueConstraint("name"),
)
child = Table(
    "child",
    test_metadata,
    Column("id", Integer, primary_key=True),
    Column("parent_id", Integer, ForeignKey("parent.id", ondelete="CASCADE"), nullable=False),
)


@pytest.fixture
def schema_engine(engine: Engine) -> Iterator[Engine]:
    test_metadata.create_all(engine)
    yield engine
    test_metadata.drop_all(engine)


def _foreign_keys_enabled(engine: Engine) -> int:
    with engine.connect() as connection:
        value: int = connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one()
        return value


# --- engine construction ------------------------------------------------------


def test_engine_connects(engine: Engine) -> None:
    with engine.connect() as connection:
        assert connection.execute(text("SELECT 1")).scalar_one() == 1


@pytest.mark.parametrize("url", ["sqlite://", "sqlite:///:memory:"])
def test_in_memory_sqlite_uses_static_pool(url: str) -> None:
    engine = build_engine(url)
    try:
        assert is_in_memory_sqlite(url)
        assert isinstance(engine.pool, StaticPool)
    finally:
        engine.dispose()


def test_in_memory_database_is_shared_across_connections(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE shared (id INTEGER)")
    with engine.connect() as connection:
        tables = connection.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).scalars()
        assert "shared" in list(tables)


def test_file_sqlite_does_not_use_static_pool(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'file.db'}"
    engine = build_engine(url)
    try:
        assert is_sqlite(url)
        assert not is_in_memory_sqlite(url)
        assert not isinstance(engine.pool, StaticPool)
    finally:
        engine.dispose()


def test_relative_sqlite_path_resolves_against_working_directory(tmp_path: Path) -> None:
    # conftest has chdir'ed into tmp_path.
    engine = build_engine("sqlite:///./relative.db")
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        assert (tmp_path / "relative.db").exists()
    finally:
        engine.dispose()


def test_is_sqlite_rejects_other_backends() -> None:
    assert not is_sqlite("postgresql+psycopg://u:p@localhost/db")
    assert not is_in_memory_sqlite("postgresql+psycopg://u:p@localhost/db")


# --- foreign-key enforcement --------------------------------------------------


def test_foreign_keys_enabled_on_in_memory_engine(engine: Engine) -> None:
    assert _foreign_keys_enabled(engine) == 1


def test_foreign_keys_enabled_on_every_pooled_connection(tmp_path: Path) -> None:
    engine = build_engine(f"sqlite:///{tmp_path / 'pool.db'}")
    try:
        # Hold two connections at once so the pool must open two DBAPI connections.
        with engine.connect() as first, engine.connect() as second:
            assert first.connection.dbapi_connection is not second.connection.dbapi_connection
            for connection in (first, second):
                assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
        # Connections opened after the pool is discarded get the pragma too.
        engine.dispose()
        assert _foreign_keys_enabled(engine) == 1
    finally:
        engine.dispose()


def test_foreign_key_violation_is_rejected(schema_engine: Engine) -> None:
    with (
        pytest.raises(IntegrityError, match="FOREIGN KEY constraint failed"),
        schema_engine.begin() as connection,
    ):
        connection.execute(insert(child).values(id=1, parent_id=999))


def test_on_delete_cascade_is_enforced(schema_engine: Engine) -> None:
    with schema_engine.begin() as connection:
        connection.execute(insert(parent).values(id=1, name="p"))
        connection.execute(insert(child).values(id=1, parent_id=1))
        connection.execute(parent.delete().where(parent.c.id == 1))
        assert connection.execute(select(child)).all() == []


# --- sessions -----------------------------------------------------------------


def test_session_factory_settings(engine: Engine) -> None:
    factory = build_session_factory(engine)

    assert factory.kw["bind"] is engine
    assert factory.kw["autoflush"] is False
    assert factory.kw["expire_on_commit"] is False


def test_failed_transaction_rolls_back_and_session_stays_usable(schema_engine: Engine) -> None:
    factory = build_session_factory(schema_engine)

    with factory() as session:
        session.execute(insert(parent).values(id=1, name="kept"))
        session.commit()

        session.execute(insert(parent).values(id=2, name="discarded"))
        with pytest.raises(IntegrityError):
            session.execute(insert(parent).values(id=3, name="kept"))  # unique violation
        session.rollback()

        names = session.execute(select(parent.c.name).order_by(parent.c.id)).scalars().all()
        assert names == ["kept"]


# --- metadata -----------------------------------------------------------------


def test_base_metadata_uses_naming_convention() -> None:
    configured = dict(Base.metadata.naming_convention)

    assert NAMING_CONVENTION.items() <= configured.items()


def test_naming_convention_produces_deterministic_names(engine: Engine) -> None:
    ddl = " ".join(str(CreateTable(table).compile(engine)) for table in (parent, child))

    assert "CONSTRAINT pk_parent PRIMARY KEY" in ddl
    assert "CONSTRAINT uq_parent_name UNIQUE" in ddl
    assert "CONSTRAINT fk_child_parent_id_parent FOREIGN KEY" in ddl


def test_no_domain_tables_are_registered_yet() -> None:
    # P0.4 boundary: Base exists, but no ORM models have been defined.
    assert Base.metadata.tables == {}
