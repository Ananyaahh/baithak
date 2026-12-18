"""Shared column types and helpers in app.models.types."""

from datetime import UTC, datetime, timedelta, timezone
from enum import StrEnum

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql, sqlite

from app.models.types import NaiveDatetimeError, UTCDateTime, enum_type, partial_index

SQLITE = sqlite.dialect()


def test_utc_datetime_rejects_naive_values() -> None:
    with pytest.raises(NaiveDatetimeError):
        UTCDateTime().process_bind_param(datetime(2027, 1, 1), SQLITE)


def test_utc_datetime_converts_aware_values_to_utc() -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    value = datetime(2027, 1, 1, 5, 30, tzinfo=ist)

    stored = UTCDateTime().process_bind_param(value, SQLITE)

    assert stored == datetime(2027, 1, 1, 0, 0, tzinfo=UTC)
    assert stored is not None and stored.tzinfo is UTC


def test_utc_datetime_attaches_utc_to_naive_results() -> None:
    loaded = UTCDateTime().process_result_value(datetime(2027, 1, 1, 12, 0), SQLITE)

    assert loaded == datetime(2027, 1, 1, 12, 0, tzinfo=UTC)


def test_utc_datetime_normalises_aware_results_to_utc() -> None:
    # PostgreSQL returns aware values, possibly in the session time zone.
    ist = timezone(timedelta(hours=5, minutes=30))

    loaded = UTCDateTime().process_result_value(datetime(2027, 1, 1, 5, 30, tzinfo=ist), SQLITE)

    assert loaded == datetime(2027, 1, 1, 0, 0, tzinfo=UTC)
    assert loaded is not None and loaded.tzinfo is UTC


def test_utc_datetime_passes_none_through() -> None:
    assert UTCDateTime().process_bind_param(None, SQLITE) is None
    assert UTCDateTime().process_result_value(None, SQLITE) is None


class _Colour(StrEnum):
    RED = "RED"
    GREEN = "GREEN"


def test_enum_type_is_a_named_varchar_with_check() -> None:
    column_type = enum_type(_Colour, name="colour", length=8)

    assert column_type.native_enum is False
    assert column_type.create_constraint is True
    assert column_type.name == "colour"
    assert column_type.length == 8
    assert column_type.enums == ["RED", "GREEN"]


def test_enum_type_rejects_too_short_length() -> None:
    with pytest.raises(ValueError, match="do not fit"):
        enum_type(_Colour, name="colour", length=3)


def test_partial_index_sets_both_dialect_predicates() -> None:
    table = sa.Table("t", sa.MetaData(), sa.Column("a", sa.Integer), sa.Column("kind", sa.String))
    index = partial_index("uqx_t_a", "a", unique=True, where="kind = 'X'")
    table.append_constraint(index)

    for dialect in (SQLITE, postgresql.dialect()):  # type: ignore[no-untyped-call]
        ddl = str(sa.schema.CreateIndex(index).compile(dialect=dialect))
        assert ddl.startswith("CREATE UNIQUE INDEX uqx_t_a ON t (a) WHERE kind = 'X'")
