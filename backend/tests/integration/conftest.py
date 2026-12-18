"""Fixtures for service-layer tests.

Each test gets its own copy of a SQLite file created by the real Alembic
migration, accessed through the application engine (foreign keys on). File
databases (not in-memory) allow several connections, which the concurrency
tests need.
"""

import io
import shutil
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import build_engine, build_session_factory
from app.models import Organizer
from app.services.event_inputs import Changed
from app.services.events import EventRef, create_event, load_event

BACKEND_DIR = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def migrated_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("migrated") / "template.db"
    config = Config(str(BACKEND_DIR / "alembic.ini"), stdout=io.StringIO())
    config.attributes["configure_logger"] = False
    config.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(config, "head")
    return path


@pytest.fixture
def db_engine(migrated_template: Path, tmp_path: Path) -> Iterator[Engine]:
    path = tmp_path / "service.db"
    shutil.copy(migrated_template, path)
    engine = build_engine(f"sqlite:///{path}")
    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(db_engine: Engine) -> sessionmaker[Session]:
    return build_session_factory(db_engine)


@pytest.fixture
def db(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as session:
        yield session


@dataclass
class World:
    """One organizer's event, driven through the real services.

    ``apply`` passes the current revision as ``expected_revision`` and then
    re-reads it, like a well-behaved client.
    """

    session: Session
    ref: EventRef
    revision: int

    def apply(self, service: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        result = service(self.session, self.ref, self.revision, *args, **kwargs)
        self.refresh()
        return result.value if isinstance(result, Changed) else result

    def refresh(self) -> None:
        self.revision = load_event(self.session, self.ref).revision
        self.session.commit()  # end the read transaction


def make_organizer(session: Session) -> uuid.UUID:
    organizer = Organizer(display_name="Organizer")
    session.add(organizer)
    session.commit()
    return organizer.id


def make_world(session: Session, *, is_winter_event: bool = False) -> World:
    organizer_id = make_organizer(session)
    event = create_event(session, organizer_id, name="Wedding", is_winter_event=is_winter_event)
    return World(session, EventRef(organizer_id, event.id), event.revision)


@pytest.fixture
def world(db: Session) -> World:
    return make_world(db)


@pytest.fixture
def new_world() -> Callable[..., World]:
    """Factory for additional worlds (other organizers/events) in one test.

    Test modules cannot import from conftest (``--import-mode=importlib``),
    so helpers are exposed as fixtures.
    """
    return make_world
