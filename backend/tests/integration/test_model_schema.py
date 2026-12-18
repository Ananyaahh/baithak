"""Schema-level rules of docs/database-design.md v1.1, checked on the models and
on a database created by the real Alembic migration.

Covers validation items V2, V3, V5, V7, V11 and V19 (design §16).
"""

import io
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine

import app.models  # noqa: F401  (registers the domain tables)
from app.db.base import Base
from app.db.session import build_engine

BACKEND_DIR = Path(__file__).resolve().parents[2]

DOMAIN_TABLES = {
    "organizers",
    "events",
    "venues",
    "zones",
    "venue_tables",
    "guests",
    "households",
    "household_members",
    "guest_preferences",
    "seating_constraints",
    "input_snapshots",
    "optimization_runs",
    "optimization_run_baselines",
    "seating_plans",
    "assignments",
    "plan_metrics",
    "plan_publications",
    "gamification_achievements",
}

# design §15 inventory, plus the two FK-coverage indexes required by §4.5
# (ix_plan_publications_published_by, ix_achievements_organizer).
EXPECTED_INDEXES = {
    "ix_zones_event_venue",
    "ix_venue_tables_event_venue",
    "ix_venue_tables_event_zone",
    "ix_guests_event_status",
    "ix_household_members_event_household",
    "ix_household_members_event_guest",
    "uqx_guest_preferences_one_zone",
    "uqx_guest_preferences_one_warmth",
    "uqx_guest_preferences_companion_pair",
    "ix_guest_preferences_event_guest",
    "ix_guest_preferences_event_companion",
    "ix_guest_preferences_event_zone",
    "uqx_seating_constraints_keep_apart_pair",
    "uqx_seating_constraints_one_pin",
    "uqx_seating_constraints_one_lock",
    "ix_seating_constraints_event_guest",
    "ix_seating_constraints_event_other_guest",
    "ix_seating_constraints_event_table",
    "ix_input_snapshots_event_revision",
    "ix_optimization_runs_event_started",
    "ix_optimization_runs_event_snapshot",
    "ix_optimization_runs_status",
    "ix_run_baselines_event_plan",
    "ix_seating_plans_event_snapshot",
    "ix_seating_plans_event_derived_from",
    "ix_assignments_plan_table",
    "ix_assignments_event_guest",
    "ix_assignments_event_table",
    "ix_plan_metrics_event_plan",
    "ix_plan_publications_event_plan",
    "ix_plan_publications_published_by",
    "uqx_achievements_personal",
    "uqx_achievements_event",
    "ix_achievements_organizer",
}

# Columns that scope a row rather than identify a referenced row (design §5).
SCOPE_COLUMNS = {"event_id"}


def _tables() -> list[sa.Table]:
    return list(Base.metadata.sorted_tables)


def _all_names() -> list[str]:
    names: list[str] = []
    for table in _tables():
        names.extend(str(c.name) for c in table.constraints)
        names.extend(str(i.name) for i in table.indexes)
    return names


def _is_partial(index: sa.Index) -> bool:
    return index.dialect_options["sqlite"]["where"] is not None


# --- models -------------------------------------------------------------------


def test_registered_tables_match_the_design() -> None:
    assert set(Base.metadata.tables) == DOMAIN_TABLES


def test_index_inventory_matches_the_design() -> None:
    indexes = {str(i.name) for t in _tables() for i in t.indexes}

    assert indexes == EXPECTED_INDEXES


def test_every_index_is_explicitly_named() -> None:
    # Convention-generated index names repeat the table name in each column
    # label (e.g. ix_guests_event_id_guests_...), and collide for two indexes
    # on the same column (review finding #1).
    for table in _tables():
        for index in table.indexes:
            assert re.match(r"^(ix|uqx)_", str(index.name)), index.name
            assert f"{table.name}_{table.name}" not in str(index.name)


def test_all_constraint_and_index_names_are_unique() -> None:
    names = _all_names()

    duplicates = {n for n in names if names.count(n) > 1}
    assert duplicates == set()


def test_all_names_fit_postgresql_identifier_limit() -> None:
    too_long = [n for n in _all_names() if len(n.encode()) > 63]

    assert too_long == []


def test_every_check_constraint_is_named_by_convention() -> None:
    for table in _tables():
        for constraint in table.constraints:
            if isinstance(constraint, sa.CheckConstraint):
                assert str(constraint.name).startswith(f"ck_{table.name}_"), constraint.name


def test_foreign_key_graph_has_no_cycles() -> None:
    graph: dict[str, set[str]] = {t.name: set() for t in _tables()}
    for table in _tables():
        for fk in table.foreign_key_constraints:
            if fk.referred_table.name != table.name:  # self-reference allowed
                graph[table.name].add(fk.referred_table.name)

    visiting: set[str] = set()
    done: set[str] = set()

    def visit(node: str) -> None:
        assert node not in visiting, f"foreign-key cycle through {node}"
        if node in done:
            return
        visiting.add(node)
        for target in graph[node]:
            visit(target)
        visiting.remove(node)
        done.add(node)

    for node in graph:
        visit(node)


def test_only_self_reference_is_the_manual_plan_base() -> None:
    self_refs = {
        (t.name, tuple(fk.column_keys))
        for t in _tables()
        for fk in t.foreign_key_constraints
        if fk.referred_table.name == t.name
    }

    assert self_refs == {("seating_plans", ("event_id", "derived_from_plan_id"))}


def test_every_foreign_key_is_covered_by_an_index() -> None:
    """V19: each FK has a non-partial index whose leading columns match.

    An index led by the referenced-ID column alone also counts, because the
    scope column (``event_id``) adds no selectivity to a lookup by ID.
    """
    uncovered = []
    for table in _tables():
        candidates = [[c.name for c in i.columns] for i in table.indexes if not _is_partial(i)]
        candidates += [
            [c.name for c in con.columns]
            for con in table.constraints
            if isinstance(con, sa.UniqueConstraint | sa.PrimaryKeyConstraint)
        ]
        for fk in table.foreign_key_constraints:
            cols = list(fk.column_keys)
            id_cols = [c for c in cols if c not in SCOPE_COLUMNS] or cols
            if not any(
                set(cand[: len(cols)]) == set(cols) or cand[: len(id_cols)] == id_cols
                for cand in candidates
            ):
                uncovered.append(f"{table.name}{cols}")

    assert uncovered == []


def test_partial_indexes_declare_both_dialect_predicates() -> None:
    partial = [i for t in _tables() for i in t.indexes if _is_partial(i)]

    assert {str(i.name) for i in partial} == {n for n in EXPECTED_INDEXES if n.startswith("uqx_")}
    for index in partial:
        sqlite_where = index.dialect_options["sqlite"]["where"]
        postgresql_where = index.dialect_options["postgresql"]["where"]
        assert postgresql_where is not None, index.name
        assert str(sqlite_where) == str(postgresql_where)
        assert index.unique


def test_event_scoped_references_use_composite_foreign_keys() -> None:
    # Every FK from an event-scoped table to another event-scoped table must
    # include event_id (design §5); only events/organizers are referenced alone.
    single_column_targets = {"events", "organizers"}
    for table in _tables():
        for fk in table.foreign_key_constraints:
            target = fk.referred_table.name
            if target in single_column_targets:
                continue
            assert "event_id" in fk.column_keys, f"{table.name} -> {target}"


# --- migrated database -----------------------------------------------------------


@pytest.fixture(scope="module")
def migrated_engine(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Engine]:
    path = tmp_path_factory.mktemp("schema") / "schema.db"
    config = Config(str(BACKEND_DIR / "alembic.ini"), stdout=io.StringIO())
    config.attributes["configure_logger"] = False
    config.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(config, "head")
    engine = build_engine(f"sqlite:///{path}")
    yield engine
    engine.dispose()


def _table_sql(engine: Engine, table: str) -> str:
    with engine.connect() as connection:
        sql = connection.execute(
            sa.text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = :n"),
            {"n": table},
        ).scalar_one()
    return str(sql)


def test_migration_creates_every_named_index(migrated_engine: Engine) -> None:
    inspector = sa.inspect(migrated_engine)
    created = {
        str(index["name"])
        for table in inspector.get_table_names()
        for index in inspector.get_indexes(table)
    }

    assert created == EXPECTED_INDEXES


def test_migration_creates_partial_indexes_with_predicates(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        rows = connection.execute(
            sa.text(
                "SELECT name, sql FROM sqlite_master WHERE type = 'index' AND name LIKE 'uqx_%'"
            )
        ).all()

    assert {name for name, _ in rows} == {n for n in EXPECTED_INDEXES if n.startswith("uqx_")}
    for name, sql in rows:
        assert "UNIQUE" in sql and " WHERE " in sql, name


def test_migration_creates_composite_foreign_keys(migrated_engine: Engine) -> None:
    fks = sa.inspect(migrated_engine).get_foreign_keys("assignments")

    assert {
        (tuple(fk["constrained_columns"]), fk["referred_table"], tuple(fk["referred_columns"]))
        for fk in fks
    } == {
        (("event_id", "plan_id"), "seating_plans", ("event_id", "id")),
        (("event_id", "guest_id"), "guests", ("event_id", "id")),
        (("event_id", "table_id"), "venue_tables", ("event_id", "id")),
    }


def test_migration_names_check_constraints_by_convention(migrated_engine: Engine) -> None:
    for table in _tables():
        sql = _table_sql(migrated_engine, table.name)
        for constraint in table.constraints:
            if isinstance(constraint, sa.CheckConstraint):
                assert f"CONSTRAINT {constraint.name} CHECK" in sql, constraint.name


def test_migration_uses_explicit_names_for_long_foreign_keys(migrated_engine: Engine) -> None:
    sql = _table_sql(migrated_engine, "optimization_run_baselines")

    assert "CONSTRAINT fk_run_baselines_run FOREIGN KEY" in sql
    assert "CONSTRAINT fk_run_baselines_plan FOREIGN KEY" in sql
