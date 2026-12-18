"""Column types and helpers shared by all domain models.

See docs/database-design.md §4 for the conventions implemented here.
"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator


class NaiveDatetimeError(ValueError):
    """Raised when a datetime without timezone information is written."""


class UTCDateTime(TypeDecorator[datetime]):
    """Timezone-aware UTC datetimes on every backend (design §4.2).

    SQLite stores no timezone and returns naive values, so UTC is attached on
    read. Naive values are rejected on write instead of being guessed.
    """

    impl = sa.DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise NaiveDatetimeError("Datetime values must be timezone-aware.")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


# JSON on SQLite (stored as TEXT); JSONB on PostgreSQL (design §4.4, DQ-3).
JSONType = sa.JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    """The application clock for timestamps (design §4.2)."""
    return datetime.now(UTC)


def enum_type(enum_class: type[StrEnum], *, name: str, length: int) -> sa.Enum:
    """A VARCHAR column restricted by a named CHECK constraint (design §4.3).

    The constraint is named ``ck_<table>_<name>`` by the naming convention.
    """
    longest = max(len(member.value) for member in enum_class)
    if longest > length:
        raise ValueError(f"{enum_class.__name__} values do not fit in VARCHAR({length}).")
    return sa.Enum(
        enum_class,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=length,
        validate_strings=True,
        values_callable=_enum_values,
    )


def _enum_values(enum_class: type[StrEnum]) -> list[str]:
    return [member.value for member in enum_class]


def partial_index(
    name: str, *columns: str, where: str, unique: bool = False, **kwargs: Any
) -> sa.Index:
    """An explicitly named index restricted by ``where`` on SQLite and PostgreSQL.

    Both dialect predicates must be declared, otherwise one backend silently
    gets a full index (design §6.9, V3).
    """
    predicate = sa.text(where)
    return sa.Index(
        name,
        *columns,
        unique=unique,
        sqlite_where=predicate,
        postgresql_where=predicate,
        **kwargs,
    )
