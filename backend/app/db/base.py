"""Declarative base shared by all ORM models.

Domain models will subclass ``Base``. The naming convention gives every
constraint and index a deterministic name, which Alembic needs to emit
reliable ALTER/DROP statements, especially on SQLite where constraints can
only be changed through batch (table-rebuild) migrations.
"""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_N_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Base class for ORM models. Its metadata is Alembic's target metadata."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
