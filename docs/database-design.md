# Baithak — P1.2 Database Architecture

| | |
|---|---|
| **Version** | 1.2 |
| **Status** | Draft for approval. No models or migrations exist yet. |
| **Date** | 2026-12-17 |
| **Companion document** | [`domain-specification.md`](domain-specification.md) (P1.1 — Domain Specification v1.2) |
| **Builds on** | P0 backend (commit `14b1085`): `app/db/base.py`, `app/db/session.py`, `app/db/migration.py`, `alembic/env.py`, `app/api/errors.py` |

This document describes how the P1.1 domain is persisted. Rule IDs (`BR-…`),
decision IDs (`D…`) and open questions (`OQ-…`) refer to the domain
specification. Database-only open questions are numbered `DQ-…` (§17).
Appendix A maps every review finding (#1–#26) to the section that addresses it.

Every statement is marked as one of:

- **Confirmed**: an approved decision (§2).
- **Proposed**: the recommended design. Implement it unless it is changed during review.
- **Validate**: must be proven by a test or spike before it is relied on (§16).
- **Open**: unresolved; not to be decided silently in code.

### Change log

| Version | Change |
|---|---|
| 1.0 | Initial P1.2 design. |
| 1.1 | Applied review findings #1–#26 and decisions D16–D27. Added `input_snapshots`, `optimization_run_baselines`, manual plans, two revision counters with guard/bump statements, organizer-scoped access, solver limits, transaction-safe publication, explicit index names with an inventory, no FK cycles, per-table timestamp policy, extended validation checklist. |
| 1.2 | P2 closure (domain D28–D32): confirmed lock semantics, `no_included_guests` rejection, provisional limit values and the `solver_busy` response, one validator implementation, two indexes added to the inventory (§15). No schema change. |

---

## 1. Scope

In scope: the relational schema, keys, constraints, indexes, transaction and
concurrency patterns, lifecycle of immutable records, deletion/archival and
gamification storage.

Out of scope: solver internals, API shapes, the authentication mechanism (OQ-8), deployment.

---

## 2. Confirmed decisions

| ID | Decision | Source |
|---|---|---|
| A1 | **SQLite locally** (development, tests); **PostgreSQL in production**. | P1.2 brief |
| A2 | **SQLAlchemy 2.x** (synchronous ORM, typed `Mapped[...]` models) and **Alembic** migrations. | P1.2 brief |
| A3 | **UUID primary keys** on every table. | P1.2 brief |
| A4 | **UTC timestamps** everywhere. | P1.2 brief |
| A5 | **Normalized venue structure**: `Venue` → `Zone` → `Table`. | P1.2 brief |
| A6 | **Typed relational constraints**: preferences and constraints reference guests, zones and tables through real foreign-key columns with type-specific CHECKs, never free-form JSON. | P1.2 brief |
| A7 | **Synchronous optimization initially**, under configurable limits. | P1.2 brief, D26 |
| A8 | **Event revision** for optimistic concurrency, plus a separate **input revision** for staleness. | P1.2 brief, D23 |
| A9 | Seating plans are **immutable versions**; history is preserved. | D7, D8 |
| A10 | Publication is **explicit, atomic, transaction-safe**, with history. | D6, D27 |
| A11 | **No circular foreign keys** between tables. | D24 |
| A12 | **Every index has an explicit name**; all index and constraint names are unique. | Review decision 13 |
| A13 | **Organizer-scoped data access**; authentication mandatory before shared deployment. | D25 |
| A14 | Manual plans are stored as immutable plan versions validated like solver plans. | D16 |
| A15 | **Table locks** keep exactly the lock reference's guests who are still included; no effect without a reference (initial runs). | D28 |
| A16 | Optimization requests and manual plans with **zero included guests** are rejected (422, `no_included_guests`) before anything is written. | D29 |
| A17 | **Provisional limit values**; over-limit requests are rejected, never capped; concurrency saturation → 503 `solver_busy`. | D30 |

---

## 3. Consistency with the existing P0 implementation

This design changes no P0 code. It relies on P0 as it is:

| P0 fact | Consequence for P1.2 |
|---|---|
| `Base` uses `NAMING_CONVENTION`. The `ix` pattern `ix_%(column_0_N_label)s` builds names from columns only (for example `ix_guests_event_id_guests_attendance_status`, verified). Two indexes on the same column therefore collide (verified: `OperationalError: index … already exists`). | **Every `Index` gets an explicit `name=`** (A12, §15). Unique *constraints*, FKs, PKs and CHECKs keep convention names. CHECKs need an explicit `name=` because the `ck` pattern uses `%(constraint_name)s`. |
| The app engine enables `PRAGMA foreign_keys=ON` on every SQLite connection. | FK enforcement and `ON DELETE` actions behave the same on SQLite and PostgreSQL at runtime. |
| Migrations on SQLite run with FKs **off** inside one transaction, followed by `PRAGMA foreign_key_check` (`app/db/migration.py`). | Data migrations must not rely on `ON DELETE CASCADE`. Any FK violation left by a migration rolls back the whole migration. |
| Alembic: `render_as_batch=True`, `compare_type=True`. | SQLite changes recreate tables; named constraints are required to preserve them (V6). |
| `alembic/env.py` uses `Base.metadata`; no model modules are imported yet. | Each model module must be imported in `env.py`, or through one `app.models` package import, as it is added. |
| Synchronous engine; per-request `Session` (`autoflush=False`, `expire_on_commit=False`); services own commits. | Transaction boundaries in §7–§11 are owned by services, never by route handlers. |
| Error contract: `NotFoundError` 404, `ConflictError` 409, `DomainValidationError` 422; 500 never leaks internals. | Revision mismatch, archived event and publication races → `ConflictError`. Manual-edit violations, a replan without a published plan, and over-limit parameters → `DomainValidationError` (with violation details). A "solver busy" response needs a **new** error type, which extends the P0 contract (OQ-19). |
| FastAPI runs sync endpoints in a bounded thread pool. | Synchronous solves occupy pool threads; hence the concurrent-solve limit (§8.1). |
| Default `database_url` is `sqlite:///./db.sqlite3`; no PostgreSQL driver is installed. | PostgreSQL needs a driver dependency before production use (DQ-1). |

---

## 4. Physical conventions

### 4.1 Primary keys (A3)

- Column `id`, `sqlalchemy.Uuid` (`as_uuid=True`): native `uuid` on PostgreSQL, `CHAR(32)` hex on SQLite.
- Generated by the application (`uuid.uuid4()`), so IDs are known before flush. UUIDv7 is Open (DQ-2).
- Raw SQL in migrations must account for the different storage on the two backends.

### 4.2 Timestamps (A4)

- `DateTime(timezone=True)` through one `UTCDateTime` `TypeDecorator` that rejects naive datetimes on write and attaches UTC on read (SQLite returns naive values) (V1).
- Values come from the application clock (`datetime.now(UTC)`), not `server_default`, so both backends behave the same.
- **Per-table policy:**

| Policy | Tables |
|---|---|
| `created_at` + `updated_at` | `organizers`, `events`, `venues`, `zones`, `venue_tables`, `guests`, `households`, `guest_preferences`, `seating_constraints` |
| `created_at` only (insert/delete, never update) | `household_members`, `input_snapshots`, `optimization_run_baselines`, `seating_plans` |
| Domain timestamps instead of `created_at` | `optimization_runs` (`started_at`, `finished_at`); `plan_publications` (`published_at` = creation time); `gamification_achievements` (`awarded_at` = creation time) |
| No own timestamp (written in the same transaction as their plan; use the plan's `created_at`) | `assignments`, `plan_metrics` |

### 4.3 Enumerations (Proposed)

`Enum(..., native_enum=False, create_constraint=True, length=N, name="…")`:
stored as `VARCHAR` with a named CHECK on both backends. This avoids PostgreSQL
native enum types. Values are the uppercase strings of the domain specification.

### 4.4 JSON (Proposed)

- SQLAlchemy `JSON` (TEXT on SQLite). `JSONB` on PostgreSQL via `with_variant` is Open (DQ-3).
- JSON is used **only for derived or archival data**: snapshots, ignored items, explanations, diagnoses, metric details, weights. Never for inputs that need referential integrity (A6).
- Snapshots and explanations reference guests and tables by ID only and contain **no direct identifiers** (no names or contact data). They are **pseudonymous**, not anonymous: they hold attributes such as accessibility requirements linked to guest IDs. Erasure (OQ-14) therefore relies on anonymising the `guests` row, which breaks the link between ID and person.

### 4.5 Foreign-key delete behavior (Proposed)

| Relationship kind | `ON DELETE` |
|---|---|
| Input children of a guest (memberships, preferences, constraints naming the guest) | `CASCADE` |
| Memberships of a household | `CASCADE` |
| References to zones and tables from inputs | `RESTRICT` (deleting a table that has a pin or lock is an explicit service decision) |
| Anything referenced by history (snapshots, runs, baselines, plans, assignments, metrics, publications, achievements) | `RESTRICT` |
| Parent `events`, `organizers` | `RESTRICT` (§13) |

Every FK's referencing columns are covered by an index whose leading columns match, so `RESTRICT`/`CASCADE` checks never scan a table (V19).

### 4.6 Naming

- Table names: plural snake_case. The domain entity **Table** is stored as `venue_tables` (model `VenueTable`) (DQ-4).
- **Index names are explicit** and unique across the whole database. Both PostgreSQL (per schema) and SQLite (per database) put indexes in one shared namespace, and on PostgreSQL unique and primary-key constraints create indexes in that same namespace. The full inventory is in §15.
- All identifiers must be ≤ 63 bytes (PostgreSQL limit). SQLAlchemy may shorten over-long names differently per dialect, so any convention name that would exceed 63 bytes gets an explicit name instead (V5). §15 lists the known cases.

### 4.7 No circular foreign keys (A11, D24)

The FK graph is acyclic. Earlier drafts had two cycles. They are removed by:

- having no "current publication" pointer on `events`: the current publication is derived from `plan_publications` (§11);
- storing the replanning baseline in a separate table, `optimization_run_baselines`, instead of on `optimization_runs`.

The only self-reference is `seating_plans.derived_from_plan_id` → `seating_plans` (manual plans). A self-reference creates no table-ordering cycle and needs no `use_alter`; the base row always exists before the derived row. A metadata test asserts there are no cycles between tables (V7).

Dependency order: `organizers` → `events` → `venues` → `zones` → `venue_tables`; `events` → `guests`, `households` → `household_members`, `guest_preferences`, `seating_constraints`; `events` → `input_snapshots` → `optimization_runs` → `seating_plans` → `assignments`, `plan_metrics`, `plan_publications`, `optimization_run_baselines`; `organizers`, `events` → `gamification_achievements`.

---

## 5. Isolation and organizer-scoped access

Three layers:

1. **Schema (Proposed; V2).** Every event-scoped table carries a non-null `event_id` and, where it is referenced, declares `UNIQUE (event_id, id)`. References between event-scoped rows are **composite foreign keys** `(event_id, x_id) → target(event_id, id)`. With `MATCH SIMPLE`, a composite FK with a NULL `x_id` is not checked, which is correct for optional references. `gamification_achievements` uses `(organizer_id, event_id) → events(organizer_id, id)`.
2. **Organizer-scoped data access (Confirmed, D25).** Repositories receive the requesting organizer's ID and the event ID. The event is resolved with `WHERE id = :event_id AND organizer_id = :organizer_id`. Every event-scoped query filters by that resolved `event_id`, never by entity ID alone. The guard and bump statements in §7.2 include `organizer_id` in their `WHERE` clause.
3. **Response (Proposed).** An event of another organizer, or any record outside the resolved event, is reported as `NotFoundError` (404), so existence is not disclosed.

**Authentication is mandatory before any shared deployment** (D25, BR-ISO-3). Until it exists, the organizer context is supplied by a local-only mechanism that is still Open (OQ-21). That mechanism must not be enabled in a shared deployment.

---

## 6. Table inventory

Notation: **NN** = not null. "UQ(event_id, id)" is a composite-FK target (§5).
Index names are listed per table and collected in §15. Column lengths are Proposed.

```
organizers ─┬─< events ─┬─ venues ─┬─< zones ─────────┐
            │           │          └─< venue_tables >─┘ (zone optional)
            │           ├─< guests ─┬─< household_members >── households
            │           │           ├─< guest_preferences  (→ zone | companion guest)
            │           │           └─< seating_constraints (→ guest | table)
            │           ├─< input_snapshots ─┬─< optimization_runs ─< seating_plans ─┬─< assignments
            │           │                    └──────────────────────────<─┘ (snapshot)  ├─< plan_metrics
            │           │                                                              └── derived_from (self)
            │           ├─< optimization_run_baselines (run → baseline plan)
            │           └─< plan_publications (→ seating_plan)
            └─< gamification_achievements (→ event, optional)
```

### 6.1 `organizers`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `display_name` | VARCHAR(200) | NN | |
| `created_at`, `updated_at` | UTC timestamp | NN | |

Authentication identity columns are absent until OQ-8 is decided.

### 6.2 `events`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `organizer_id` | UUID | NN | FK → `organizers.id` RESTRICT |
| `name` | VARCHAR(200) | NN | cosmetic |
| `starts_at` | UTC timestamp | null | cosmetic; Proposed (DQ-5) |
| `timezone` | VARCHAR(64) | null | IANA name for display; cosmetic; Proposed (DQ-5) |
| `is_winter_event` | BOOLEAN | NN | default false; optimization input (D12) |
| `challenges_enabled` | BOOLEAN | NN | default false; event-challenge opt-in, Proposed (OQ-12) |
| `revision` | INTEGER | NN | default 1; concurrency token (§7) |
| `input_revision` | INTEGER | NN | default 1; optimization-input version (§7) |
| `archived_at` | UTC timestamp | null | non-null = archived = read-only (D22) |
| `created_at`, `updated_at` | UTC timestamp | NN | |

CHECKs: `ck_events_revision_positive` (`revision >= 1`); `ck_events_input_revision_bounds` (`input_revision >= 1 AND input_revision <= revision`; holds because every input-revision increment also increments the revision).
Unique: `UQ(organizer_id, id)` (achievements FK target; also serves organizer lookups).

### 6.3 `venues` (one per event, OQ-3)

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `event_id` | UUID | NN | FK → `events.id` RESTRICT |
| `name` | VARCHAR(200) | NN | cosmetic |
| `created_at`, `updated_at` | UTC timestamp | NN | |

Unique: `UQ(event_id)` (one venue per event); `UQ(event_id, id)` (PostgreSQL requires a unique constraint that exactly matches the referenced columns).

### 6.4 `zones`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `event_id` | UUID | NN | |
| `venue_id` | UUID | NN | FK `(event_id, venue_id)` → `venues(event_id, id)` RESTRICT |
| `name` | VARCHAR(100) | NN | cosmetic |
| `created_at`, `updated_at` | UTC timestamp | NN | |

Unique: `UQ(venue_id, name)`; `UQ(event_id, id)`.
Index: `ix_zones_event_venue (event_id, venue_id)` (covers the composite FK).

### 6.5 `venue_tables` (domain entity **Table**)

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `event_id` | UUID | NN | |
| `venue_id` | UUID | NN | FK `(event_id, venue_id)` → `venues(event_id, id)` RESTRICT |
| `zone_id` | UUID | null | FK `(event_id, zone_id)` → `zones(event_id, id)` RESTRICT |
| `label` | VARCHAR(50) | NN | cosmetic |
| `capacity` | INTEGER | NN | seats (D19); `ck_venue_tables_capacity_positive` (`> 0`); configurable maximum enforced in services (OQ-18) |
| `is_accessible` | BOOLEAN | NN | default false (BR-HC-5) |
| `warmth_level` | SMALLINT | NN | default 0; `ck_venue_tables_warmth_range` (`BETWEEN 0 AND 3`); **0 = coldest, 3 = warmest** (D18) |
| `is_active` | BOOLEAN | NN | default true |
| `created_at`, `updated_at` | UTC timestamp | NN | |

Unique: `UQ(venue_id, label)`; `UQ(event_id, id)`.
Indexes: `ix_venue_tables_event_venue (event_id, venue_id)`; `ix_venue_tables_event_zone (event_id, zone_id)`.
With one venue per event, the event-level FK also guarantees that the zone is in the same venue. If OQ-3 makes venues reusable, a `(venue_id, zone_id)` FK is needed.

### 6.6 `guests`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `event_id` | UUID | NN | FK → `events.id` RESTRICT |
| `full_name` | VARCHAR(200) | NN | cosmetic; personal data (OQ-14) |
| `attendance_status` | VARCHAR(16) | NN | `INVITED`, `CONFIRMED`, `DECLINED`, `CANCELLED`; default `INVITED` |
| `requires_accessible_seating` | BOOLEAN | NN | default false |
| `created_at`, `updated_at` | UTC timestamp | NN | |

Unique: `UQ(event_id, id)`.
Index: `ix_guests_event_status (event_id, attendance_status)`.
Contact fields are not stored (DQ-7).

### 6.7 `households`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `event_id` | UUID | NN | FK → `events.id` RESTRICT |
| `name` | VARCHAR(200) | NN | cosmetic |
| `grouping_rule` | VARCHAR(16) | NN | `REQUIRED` or `NONE`; default `NONE`; a soft value is Open (OQ-2) |
| `created_at`, `updated_at` | UTC timestamp | NN | |

Unique: `UQ(event_id, id)`.

### 6.8 `household_members` (D3)

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `event_id` | UUID | NN | |
| `household_id` | UUID | NN | FK `(event_id, household_id)` → `households(event_id, id)` CASCADE |
| `guest_id` | UUID | NN | FK `(event_id, guest_id)` → `guests(event_id, id)` CASCADE |
| `created_at` | UTC timestamp | NN | |

Unique: **`UQ(guest_id)`**: at most one household per guest (per event, since guests are event-scoped).
Indexes: `ix_household_members_event_household (event_id, household_id)`; `ix_household_members_event_guest (event_id, guest_id)`.

### 6.9 `guest_preferences` (soft)

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `event_id` | UUID | NN | |
| `guest_id` | UUID | NN | FK `(event_id, guest_id)` → `guests` CASCADE |
| `preference_type` | VARCHAR(24) | NN | `PREFERRED_ZONE`, `COMPANION`, `WARMTH_SENSITIVITY` |
| `zone_id` | UUID | null | FK `(event_id, zone_id)` → `zones` RESTRICT |
| `companion_guest_id` | UUID | null | FK `(event_id, companion_guest_id)` → `guests` CASCADE |
| `warmth_sensitivity` | SMALLINT | null | `ck_guest_preferences_warmth_range` (`BETWEEN 1 AND 3`, OQ-16) |
| `created_at`, `updated_at` | UTC timestamp | NN | |

Shape CHECKs (named `ck_guest_preferences_shape_zone`, `_shape_companion`, `_shape_warmth`):
- `PREFERRED_ZONE` ⇒ `zone_id` NN, others NULL.
- `COMPANION` ⇒ `companion_guest_id` NN, others NULL, and `companion_guest_id <> guest_id` (`ck_guest_preferences_not_self`).
- `WARMTH_SENSITIVITY` ⇒ `warmth_sensitivity` NN, others NULL.

Indexes (explicit names; partial ones need both `sqlite_where` and `postgresql_where`, V3):

| Name | Columns | Unique | Predicate |
|---|---|---|---|
| `uqx_guest_preferences_one_zone` | `guest_id` | ✓ | `preference_type = 'PREFERRED_ZONE'` (OQ-7) |
| `uqx_guest_preferences_one_warmth` | `guest_id` | ✓ | `preference_type = 'WARMTH_SENSITIVITY'` |
| `uqx_guest_preferences_companion_pair` | `guest_id, companion_guest_id` | ✓ | `preference_type = 'COMPANION'` |
| `ix_guest_preferences_event_guest` | `event_id, guest_id` | | covers guest FK and cascades (#12) |
| `ix_guest_preferences_event_companion` | `event_id, companion_guest_id` | | covers companion FK |
| `ix_guest_preferences_event_zone` | `event_id, zone_id` | | covers zone FK |

Companion preferences are directional. Per-preference priority is not stored (DQ-8).

### 6.10 `seating_constraints` (hard)

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `event_id` | UUID | NN | |
| `constraint_type` | VARCHAR(16) | NN | `KEEP_APART`, `PIN_TO_TABLE`, `LOCK_TABLE` |
| `guest_id` | UUID | null | FK `(event_id, guest_id)` → `guests` CASCADE |
| `other_guest_id` | UUID | null | FK `(event_id, other_guest_id)` → `guests` CASCADE |
| `table_id` | UUID | null | FK `(event_id, table_id)` → `venue_tables` RESTRICT |
| `created_at`, `updated_at` | UTC timestamp | NN | |

Shape CHECKs (named `ck_seating_constraints_shape_keep_apart`, `_shape_pin`, `_shape_lock`):
- `KEEP_APART` ⇒ both guests NN, `table_id` NULL, and `guest_id < other_guest_id` (canonical order; V4).
- `PIN_TO_TABLE` ⇒ `guest_id`, `table_id` NN; `other_guest_id` NULL.
- `LOCK_TABLE` ⇒ `table_id` NN; both guests NULL.

Indexes:

| Name | Columns | Unique | Predicate |
|---|---|---|---|
| `uqx_seating_constraints_keep_apart_pair` | `guest_id, other_guest_id` | ✓ | `constraint_type = 'KEEP_APART'` |
| `uqx_seating_constraints_one_pin` | `guest_id` | ✓ | `constraint_type = 'PIN_TO_TABLE'` |
| `uqx_seating_constraints_one_lock` | `table_id` | ✓ | `constraint_type = 'LOCK_TABLE'` |
| `ix_seating_constraints_event_guest` | `event_id, guest_id` | | covers FK and cascades |
| `ix_seating_constraints_event_other_guest` | `event_id, other_guest_id` | | covers FK and cascades |
| `ix_seating_constraints_event_table` | `event_id, table_id` | | covers FK (#1 collision removed) |

Accessibility and required household grouping are hard constraints stored as attributes (§6.5–§6.7).
Contradictory inputs (e.g. a pin to an inactive table) may be stored; the pre-check reports them as `INFEASIBLE` with a diagnosis. Rejecting them on write is Open (DQ-9).

### 6.11 `input_snapshots` (supporting table)

The normalized, canonical solver input at one input revision. Used by runs and manual plans.

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `event_id` | UUID | NN | FK → `events.id` RESTRICT |
| `input_revision` | INTEGER | NN | `events.input_revision` when taken |
| `include_invited` | BOOLEAN | NN | inclusion option used (OQ-5) |
| `format_version` | SMALLINT | NN | snapshot schema version |
| `snapshot` | JSON | NN | canonical content (below) |
| `snapshot_hash` | CHAR(64) | NN | SHA-256 hex of the canonical bytes |
| `ignored_items` | JSON | NN | list of `{item_type, item_id, reason}`; may be empty (BR-INC-2) |
| `created_at` | UTC timestamp | NN | |

Unique: `UQ(event_id, id)`.
Index: `ix_input_snapshots_event_revision (event_id, input_revision)`.

**Content:**
- `is_winter_event`;
- active and inactive tables with capacity, accessibility, warmth and zone;
- zone IDs;
- **included** guests with accessibility;
- required households with their included members;
- applicable preferences and constraints;
- the IDs of excluded guests.

No names or labels (§4.4).

**Canonical form (#24):**
- UTF-8 JSON with keys sorted and no insignificant whitespace;
- every entity array sorted by ID;
- UUIDs as lowercase hyphenated strings;
- only integers, booleans, strings and null (no floats);
- `format_version` included in the hashed content.

The hash must be identical across runs and backends (V18).

### 6.12 `optimization_runs`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `event_id` | UUID | NN | FK → `events.id` RESTRICT |
| `input_snapshot_id` | UUID | NN | FK `(event_id, input_snapshot_id)` → `input_snapshots(event_id, id)` RESTRICT |
| `mode` | VARCHAR(8) | NN | `INITIAL`, `REPLAN` |
| `requested_alternatives` | SMALLINT | NN | `BETWEEN 1 AND 3` (D5) |
| `min_alternative_difference` | INTEGER | null | OQ-4 |
| `stability_mode` | VARCHAR(20) | null | `SOFT`, `FREEZE_UNAFFECTED`, `MAX_MOVES` |
| `max_moves` | INTEGER | null | `>= 0` |
| `affected_guest_ids` | JSON | null | replanning only (§8.3 of the domain specification) |
| `objective_weights` | JSON | NN | weights used (BR-SP-7) |
| `time_limit_seconds` | FLOAT | NN | `> 0`; ≤ configured maximum (service-enforced, §8.1) |
| `random_seed` | INTEGER | NN | |
| `num_workers` | SMALLINT | NN | `>= 1`; ≤ configured maximum |
| `solver_version` | VARCHAR(32) | NN | OR-Tools version |
| `status` | VARCHAR(12) | NN | `RUNNING`, `SUCCEEDED`, `FAILED` |
| `solver_status` | VARCHAR(12) | null | `OPTIMAL`, `FEASIBLE`, `INFEASIBLE`, `UNKNOWN` (primary solve) |
| `best_objective`, `best_bound`, `wall_time_seconds` | FLOAT | null | |
| `diagnosis` | JSON | null | infeasibility diagnosis incl. "proven minimal" flag |
| `failure_code` | VARCHAR(32) | null | `MODEL_INVALID`, `VALIDATION_FAILED`, `ABANDONED`, `EVENT_ARCHIVED`, `INTERNAL_ERROR`; never exception text |
| `started_at` | UTC timestamp | NN | |
| `finished_at` | UTC timestamp | null | |

Named CHECKs:
- `ck_optimization_runs_mode_stability`: `mode = 'REPLAN'` ⇔ `stability_mode IS NOT NULL`.
- `ck_optimization_runs_max_moves`: `stability_mode = 'MAX_MOVES'` ⇔ `max_moves IS NOT NULL`.
- `ck_optimization_runs_status_running`: `RUNNING` ⇒ `solver_status`, `finished_at`, `failure_code` NULL.
- `ck_optimization_runs_status_succeeded`: `SUCCEEDED` ⇒ `solver_status`, `finished_at` NN; `failure_code` NULL.
- `ck_optimization_runs_status_failed`: `FAILED` ⇒ `solver_status` NULL; `failure_code`, `finished_at` NN.

"`REPLAN` ⇔ a row exists in `optimization_run_baselines`" spans two tables and is enforced by the service and a test (V14).
Unique: `UQ(event_id, id)`.
Indexes: `ix_optimization_runs_event_started (event_id, started_at)`; `ix_optimization_runs_event_snapshot (event_id, input_snapshot_id)`; `ix_optimization_runs_status (status)` (to find abandoned runs).

### 6.13 `optimization_run_baselines` (supporting table; removes the FK cycle)

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `event_id` | UUID | NN | |
| `optimization_run_id` | UUID | NN | FK `(event_id, optimization_run_id)` → `optimization_runs(event_id, id)` RESTRICT; explicit name `fk_run_baselines_run` |
| `baseline_plan_id` | UUID | NN | FK `(event_id, baseline_plan_id)` → `seating_plans(event_id, id)` RESTRICT; explicit name `fk_run_baselines_plan` |
| `created_at` | UTC timestamp | NN | |

Unique: `UQ(optimization_run_id)` (one baseline per run).
Index: `ix_run_baselines_event_plan (event_id, baseline_plan_id)`.
It is inserted in the same transaction as the run, after the baseline plan already exists.

### 6.14 `seating_plans` (immutable)

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `event_id` | UUID | NN | |
| `source` | VARCHAR(8) | NN | `SOLVER`, `MANUAL` (D16) |
| `input_snapshot_id` | UUID | NN | FK `(event_id, input_snapshot_id)` → `input_snapshots` RESTRICT |
| `optimization_run_id` | UUID | null | FK `(event_id, optimization_run_id)` → `optimization_runs` RESTRICT |
| `derived_from_plan_id` | UUID | null | self-FK `(event_id, derived_from_plan_id)` → `seating_plans(event_id, id)` RESTRICT (manual base plan) |
| `version_number` | INTEGER | NN | `>= 1`; event-wide (OQ-13) |
| `alternative_rank` | SMALLINT | null | `BETWEEN 1 AND 3` |
| `solver_status` | VARCHAR(12) | null | `OPTIMAL`, `FEASIBLE` |
| `objective_value` | FLOAT | null | |
| `created_at` | UTC timestamp | NN | |

Named CHECKs:
- `ck_seating_plans_source_solver`: `SOLVER` ⇒ `optimization_run_id`, `alternative_rank`, `solver_status`, `objective_value` NN; `derived_from_plan_id` NULL.
- `ck_seating_plans_source_manual`: `MANUAL` ⇒ `derived_from_plan_id` NN; `optimization_run_id`, `alternative_rank`, `solver_status`, `objective_value` NULL.

A solver plan's `input_snapshot_id` must equal its run's. This is enforced by the service and a test (V14).
Unique: `UQ(event_id, version_number)`; `UQ(optimization_run_id, alternative_rank)` (NULLs for manual plans are distinct, so it does not apply to them); `UQ(event_id, id)`.
Indexes: `ix_seating_plans_event_snapshot (event_id, input_snapshot_id)`; `ix_seating_plans_event_derived_from (event_id, derived_from_plan_id)`. The run FK is covered by the `(optimization_run_id, alternative_rank)` unique constraint.

### 6.15 `assignments` (immutable)

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `event_id` | UUID | NN | |
| `plan_id` | UUID | NN | FK `(event_id, plan_id)` → `seating_plans` RESTRICT |
| `guest_id` | UUID | NN | FK `(event_id, guest_id)` → `guests` RESTRICT |
| `table_id` | UUID | NN | FK `(event_id, table_id)` → `venue_tables` RESTRICT |
| `explanation` | JSON | NN | grounded explanation (BR-EXP-1); includes `placement` (`SOLVER`, `MANUAL`, `CARRIED_FROM_BASE`); IDs only |

Unique: **`UQ(plan_id, guest_id)`**.
Indexes: `ix_assignments_plan_table (plan_id, table_id)`; `ix_assignments_event_guest (event_id, guest_id)`; `ix_assignments_event_table (event_id, table_id)` (covers the table FK for `RESTRICT` checks).

### 6.16 `plan_metrics` (immutable)

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `event_id` | UUID | NN | |
| `plan_id` | UUID | NN | FK `(event_id, plan_id)` → `seating_plans` RESTRICT |
| `metric_key` | VARCHAR(64) | NN | catalogue in code |
| `value` | FLOAT | NN | |
| `details` | JSON | null | e.g. numerator and denominator |

Unique: `UQ(plan_id, metric_key)`.
Index: `ix_plan_metrics_event_plan (event_id, plan_id)`.
Proposed keys:
- satisfaction per preference type (zone, companion, warmth);
- for replans: `kept`, `moved`, `forced_moves`, `newly_seated`, `removed`.

Implemented (P3.2): `objective.preferred_zone`, `objective.companion` and
`objective.stability`, each with value = the term's contribution and details =
its full breakdown (counts and IDs). The replan movement keys are stored as
listed. Warmth has no metric yet (D31). The catalogue is in
[`solver-objective.md`](solver-objective.md) §5.

The Harmony Meter is computed on read and returned with its formula version (BR-HM-3).

### 6.17 `plan_publications` (append-only)

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `event_id` | UUID | NN | FK → `events.id` RESTRICT |
| `plan_id` | UUID | NN | FK `(event_id, plan_id)` → `seating_plans(event_id, id)` RESTRICT |
| `sequence_number` | INTEGER | NN | `>= 1`; 1, 2, 3 … per event |
| `event_revision` | INTEGER | NN | the event's revision after this publication |
| `event_input_revision` | INTEGER | NN | the event's input revision at publication |
| `plan_was_stale` | BOOLEAN | NN | true if published with acknowledgement (OQ-9) |
| `published_by_organizer_id` | UUID | null | FK → `organizers.id`; NN once authentication exists (OQ-8) |
| `published_at` | UTC timestamp | NN | |

Unique: **`UQ(event_id, sequence_number)`**.
Index: `ix_plan_publications_event_plan (event_id, plan_id)`.
The current publication is the row with the highest `sequence_number` (§11).

### 6.18 `gamification_achievements`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | PK | |
| `organizer_id` | UUID | NN | FK → `organizers.id` RESTRICT |
| `event_id` | UUID | null | FK `(organizer_id, event_id)` → `events(organizer_id, id)` RESTRICT |
| `scope` | VARCHAR(16) | NN | `PERSONAL`, `EVENT_CHALLENGE` |
| `achievement_key` | VARCHAR(64) | NN | catalogue in code |
| `catalogue_version` | INTEGER | NN | |
| `details` | JSON | null | IDs of the triggering facts |
| `awarded_at` | UTC timestamp | NN | |

CHECK `ck_gamification_achievements_scope_event`: `scope = 'PERSONAL'` ⇔ `event_id IS NULL` (Proposed, OQ-12).

| Name | Columns | Unique | Predicate |
|---|---|---|---|
| `uqx_achievements_personal` | `organizer_id, achievement_key` | ✓ | `event_id IS NULL` |
| `uqx_achievements_event` | `organizer_id, event_id, achievement_key` | ✓ | `event_id IS NOT NULL` (also covers the event FK) |

These partial unique indexes make awards one-time. Repeatable achievements would need a different key (OQ-12).

---

## 7. Revisions and concurrency control (A8, D23)

### 7.1 Counters

| Counter | Incremented by | Used for |
|---|---|---|
| `events.revision` | every configuration change (input or cosmetic), archiving, publication | `expected_revision` check on every event mutation |
| `events.input_revision` | optimization-input changes only (BR-REV-4); always together with `revision` | staleness (§7.4) |

Optimization requests and manual edits require a matching `expected_revision` but change neither counter (BR-REV-3).
SQLAlchemy's `version_id_col` is not used: these counters version the event's whole data set, not the `events` row.

### 7.2 Statements

Every event mutation starts its transaction with **one** of these statements on the
`events` row, before any other read or write of event data.

**Bump** (configuration changes, archiving, publication):

```sql
UPDATE events
   SET revision = revision + 1,
       input_revision = input_revision + :input_change,   -- 0 or 1
       updated_at = :now
 WHERE id = :event_id AND organizer_id = :organizer_id
   AND revision = :expected_revision AND archived_at IS NULL;
```

Archiving adds `archived_at = :now` to the `SET` clause. Publication adds the stale condition (§11).

**Guard** (optimization requests, manual edits): no counter changes, but the same checks and the same lock:

```sql
UPDATE events SET revision = revision
 WHERE id = :event_id AND organizer_id = :organizer_id
   AND revision = :expected_revision AND archived_at IS NULL;
```

**Lock** (internal writes with no client revision, e.g. storing run results, §8.2):

```sql
UPDATE events SET revision = revision
 WHERE id = :event_id AND archived_at IS NULL;
```

Why an `UPDATE` and not `SELECT … FOR UPDATE`: SQLAlchemy omits `FOR UPDATE` on SQLite, and pysqlite opens a transaction only before DML. An `UPDATE` therefore takes the database write lock on SQLite and the row lock on PostgreSQL. All event mutations touch the `events` row first, so mutations of one event are **serialized**, and every read after the statement sees a stable input set (V8).

**Rowcount 0** → re-read the event (scoped by organizer) to report one reason:
- missing or another organizer's event → `NotFoundError`;
- archived → `ConflictError` (`details.reason = "archived"`);
- revision mismatch → `ConflictError` (`details.current_revision`).

Every successful mutation returns the new revision.

### 7.3 Operation matrix

| Operation | Statement | `revision` | `input_revision` |
|---|---|---|---|
| Input change (BR-REV-4) | Bump, `:input_change = 1` | +1 | +1 |
| Cosmetic change (BR-REV-5) | Bump, `:input_change = 0` | +1 | — |
| Archive | Bump + `archived_at` | +1 | — |
| Publish | Bump + stale condition (§11) | +1 | — |
| Optimization request (snapshot, Tx 1) | Guard | — | — |
| Store run results (Tx 2) | Lock | — | — |
| Manual edit | Guard | — | — |
| Create event | INSERT (revision 1, input revision 1) | — | — |

### 7.4 Stale detection

A plan is **stale** iff `input_snapshots.input_revision` (of the plan's snapshot) `< events.input_revision`. It is computed on read, never stored. Cosmetic changes cannot make a plan stale. A change that is later undone still marks plans stale; hash comparison is the precise alternative and is not used in the MVP (DQ-11).

---

## 8. Optimization runs (synchronous; A7, D26)

### 8.1 Limits (BR-LIM)

Settings follow the P0 `BAITHAK_` convention (`app/core/config.py`). The values are **provisional** (D30) until benchmarks exist (OQ-18, OQ-19):

| Setting | Provisional default | Meaning |
|---|---|---|
| `BAITHAK_SOLVER_DEFAULT_TIME_LIMIT_SECONDS` | 10 | used when the request omits a time limit |
| `BAITHAK_SOLVER_MAX_TIME_LIMIT_SECONDS` | 30 | larger requests → 422; must stay below the deployment's HTTP timeout |
| `BAITHAK_SOLVER_DEFAULT_WORKERS` | 1 | used when the request omits `num_workers` (reproducible) |
| `BAITHAK_SOLVER_MAX_WORKERS` | 4 | larger requests → 422 |
| `BAITHAK_SOLVER_MAX_CONCURRENT_SOLVES` | 2 | in-process limit on simultaneous solves |
| `BAITHAK_MAX_GUESTS_PER_EVENT` | 200 | all guests of the event, included or not |
| `BAITHAK_MAX_TABLES_PER_EVENT` | 50 | active and inactive tables |
| `BAITHAK_MAX_TABLE_CAPACITY` | 20 | largest single table capacity |
| `BAITHAK_MAX_PREFERENCES_PER_EVENT` | 400 | all soft preferences, including ignored ones |
| `BAITHAK_MAX_CONSTRAINTS_PER_EVENT` | 400 | all hard constraints, including ignored ones |

Defaults must not exceed maximums (checked at startup). Over-limit requests are rejected with 422, reason `limit_exceeded`, and are never capped. Event-size limits are checked against the snapshot in Tx 1, before anything is written.

The concurrency limit is a non-blocking in-process semaphore. It is acquired **before** Tx 1 and released in `finally`. If it cannot be acquired, the request is rejected immediately, before anything is written: HTTP 503, error code `solver_busy`, with a `Retry-After` header set to the default time limit rounded up (BR-LIM-3, D30). The limit is **per process**: total capacity is the number of processes × the limit, which deployment sizing must account for, alongside the FastAPI thread pool (§3).

### 8.2 Transaction pattern

No database transaction or connection is held while CP-SAT runs.

1. **Tx 1 – snapshot.**
   - Guard statement (§7.2). This checks `expected_revision` and the archived state, and locks the event.
   - For `REPLAN`, find the current publication (§11); if none → `DomainValidationError` (422, D20).
   - Build the canonical snapshot, the ignored items and, for replans, the affected set.
   - If the snapshot has no included guests → `DomainValidationError` (422, `no_included_guests`, D29). If it exceeds an event-size limit → 422 `limit_exceeded` (§8.1). Nothing is written.
   - Insert `input_snapshots`, then `optimization_runs` (`RUNNING`), then (`REPLAN`) `optimization_run_baselines`.
   - Commit.
2. **Solve** outside any transaction: pre-check → CP-SAT → alternatives → validator → metrics/explanations. The solver package does not import the ORM; it receives the snapshot.
   - Implemented in `app/services/run_execution.py` (P3.2).
   - The run's snapshot, its recorded parameters and weights, and the baseline plan are read in a short read transaction, which ends before CP-SAT starts. The solver gets a private copy of the snapshot.
   - The baseline is used both as the HC-7 lock reference and as the stability baseline.
   - Handled failures finalize the run. If Tx 2 fails it is rolled back whole, and the run is finalized as `FAILED`/`INTERNAL_ERROR` in a separate transaction. If that also fails, the run stays `RUNNING` and is reported as abandoned (§8.5).
   - Not yet supported, so rejected with 422 `not_supported` before anything is written: stability modes other than `SOFT`, and more than one alternative.
   - `solver_version` records the installed OR-Tools version.
3. **Tx 2 – results.**
   - Lock statement (§7.2). If it matches no row because the event is archived, update the run to `FAILED`/`EVENT_ARCHIVED` and store no plans (OQ-25).
   - Otherwise insert plans (with version numbers, §8.4), assignments and metrics, and finalize the run.
   - Commit.
   - A validator failure finalizes the run as `FAILED`/`VALIDATION_FAILED` and stores no plans.

Results are stored even if `input_revision` moved during the solve. They are history, and they are immediately reported as stale.

### 8.3 Alternatives (D5)

- Up to `requested_alternatives` plans, ranked by objective. Each one is validated independently.
- Fewer may be stored (BR-ALT-3). `INFEASIBLE` and `UNKNOWN` runs store none.

### 8.4 Version numbers (OQ-13)

`version_number = max(version_number) + 1` per event, computed **after** the Lock or Guard statement. Event writes are serialized (§7.2), so collisions cannot happen. `UQ(event_id, version_number)` is the backstop. Alternatives of one run get consecutive numbers.

### 8.5 Abandoned runs (#25)

A run is **abandoned** when `status = 'RUNNING'` and `started_at + time_limit_seconds + margin < now` (margin configurable). Reads report such a run as abandoned without writing. It is finalized exactly once by a conditional update, `UPDATE optimization_runs SET status='FAILED', failure_code='ABANDONED', finished_at=:now WHERE id=:id AND status='RUNNING'`, executed in Tx 1 of the next optimization request for the same event. An archived event accepts no new requests, so its abandoned runs are never finalized and stay reported as abandoned. (The only write after archiving is the Tx 2 finalization of a run already solving, BR-ARC-3.) Limiting an event to one `RUNNING` run is Open (DQ-12).

---

## 9. Manual plans (D16, BR-MAN)

One transaction:

1. Guard statement (§7.2).
2. Load the base plan by `(event_id, plan_id)`; 404 if absent.
3. Build the current canonical snapshot using the base plan's `include_invited` (OQ-5), including ignored items. If it has no included guests → roll back and return 422 `no_included_guests` (D29).
4. Apply the requested moves to the base assignments. Drop guests who are no longer included (reported). Newly included guests must be placed by the request.
5. Run the **plan validator** (§10.3) against the new snapshot, with the base plan as the lock reference (BR-MAN-4).
6. If there are violations → roll back and return `DomainValidationError` (422) listing each violation (rule code, guest IDs, table IDs). Nothing is stored.
7. Otherwise insert `input_snapshots`, `seating_plans` (`source = 'MANUAL'`, `derived_from_plan_id` = base, next version number), `assignments` (placement `MANUAL` or `CARRIED_FROM_BASE`) and `plan_metrics`.
8. Commit.

A manual plan is never published by this operation (BR-MAN-6).

---

## 10. Plans, assignments, validation and capacity

### 10.1 Immutability (A9)

- `input_snapshots`, `optimization_run_baselines`, `seating_plans`, `assignments`, `plan_metrics` and `plan_publications` are insert-only. Runs are updated from `RUNNING` to a final state exactly once.
- Enforcement in the MVP: repositories expose no update or delete for these tables, and tests assert this. Database triggers are deferred (DQ-13).
- Plans point at current `guests` and `venue_tables` rows through FKs. The values used to compute or validate a plan are in its snapshot, and explanations are computed from the snapshot.
- Proposed (#26): plan views show the **current** table label and guest name (cosmetic fields are not snapshotted). Renaming a table changes how old plans are labelled, not what they contain.

### 10.2 Assignment uniqueness

`UQ(plan_id, guest_id)`. There is no uniqueness on `(plan_id, table_id)`.

### 10.3 Plan validator and capacity (BR-HC, BR-VAL)

The same validator runs for solver plans (before Tx 2 inserts) and manual edits (§9). It checks against the snapshot:
- every included guest is seated exactly once;
- per-table count ≤ capacity, and the table is active;
- required households are together;
- keep-apart pairs are separated;
- accessibility is satisfied;
- pins are honored;
- locks hold relative to the baseline or base plan (D28): the guests at a locked table are exactly the reference's guests at that table who are still included.

There is **one** implementation of these rules: `app/solver/verifier.py` (pure, no ORM). The service entry point `app/services/plan_validation.py` translates the snapshot and lock reference into solver input (`app/services/solver_adapter.py`) and delegates to it. The CP-SAT engine runs the same verifier on every solution.

| Layer | Mechanism |
|---|---|
| Input | `ck_venue_tables_capacity_positive`; configured maximums (OQ-18). |
| Pre-check | Total usable capacity ≥ included guests; per-household and per-pin feasibility → `INFEASIBLE` + diagnosis. |
| Solver | Capacity constraint per active table. |
| Validator | As above. A solver violation is an internal error (`VALIDATION_FAILED`); a manual violation is a 422. |
| Database | A count-vs-capacity check is not expressible as a CHECK. A trigger is deferred (DQ-13). Plans are written once in one transaction, so there is no occupancy race. |

---

## 11. Publication (A10, D27)

One transaction:

1. Load the plan by `(event_id, plan_id)` and its snapshot's `input_revision` (P). Both are immutable, so reading them before the lock is safe. 404 if absent.
2. **Bump with stale condition** (one atomic statement):

   ```sql
   UPDATE events
      SET revision = revision + 1, updated_at = :now
    WHERE id = :event_id AND organizer_id = :organizer_id
      AND revision = :expected_revision AND archived_at IS NULL
      AND (input_revision = :p OR :stale_acknowledged);
   ```

3. Rowcount 0 → re-read and report: 404; 409 archived; 409 revision mismatch; or 409 stale (`details.reason = "stale_plan"`, OQ-9).
4. Read the now-locked event row: `plan_was_stale = (P < input_revision)`.
5. `sequence_number = max + 1` for the event; insert `plan_publications` with the new `revision`, the current `input_revision`, `plan_was_stale` and the publisher.
6. Commit.

**Why this is race-free.** Every input change must first update the same `events` row (§7.2). If such a change commits first, the publication's `UPDATE` evaluates the new `input_revision` and does not match (PostgreSQL re-checks the `WHERE` after waiting for the row lock; SQLite has a single writer). If the publication commits first, the input change fails its `expected_revision` check and the client must refresh. `UQ(event_id, sequence_number)` is a backstop against two current publications (V12).

**Current publication** = `ORDER BY sequence_number DESC LIMIT 1` per event, served by the unique constraint's index. No pointer is stored on `events`, which avoids an FK cycle (§4.7). Unpublishing (OQ-10) could later be represented as a publication row with a nullable `plan_id`.

---

## 12. SQLite and PostgreSQL concurrency considerations

| Topic | SQLite (local) | PostgreSQL (production) |
|---|---|---|
| Writers | One writer per database. pysqlite begins a transaction at the first DML. Other writers wait up to the busy timeout (pysqlite default 5 s), then get "database is locked". | Row locks. Writers on different events do not block each other. |
| Guard/bump/lock statements (§7.2) | Take the database write lock, which serializes everything. | Take the event row lock, which serializes per event. A conditional `UPDATE` re-checks its `WHERE` after waiting. |
| Read consistency within a mutation | Stable after the first `UPDATE` (no other writer can commit). | Stable for event data, because all writers of that event wait on the row lock (`READ COMMITTED` is sufficient). |
| Solve duration | No lock is held during the solve (§8.2). | Same. |
| Journal mode | P0 does not enable WAL; enabling WAL or a busy timeout is Open (DQ-14). | n/a |
| In-memory test DB | P0's `StaticPool` shares one connection, so **concurrency tests must use a file database**. | n/a |
| Partial indexes | `sqlite_where=` | `postgresql_where=`. Declare both on every partial `Index` (V3). |
| Index namespace | Per database | Per schema, shared with constraint-backed indexes (§4.6) |
| UUID storage | `CHAR(32)` hex | native `uuid` |
| Production use | Not supported as a multi-process production backend. | Target. Requires a driver dependency (DQ-1) and CI coverage (DQ-15). |

---

## 13. Deletion and archival policies

| Record | Policy |
|---|---|
| Organizer | Not deletable in the MVP. |
| Event | **Archived** (`archived_at`), not deleted. Archived = read-only (D22): the guard and bump statements reject all mutations; reads continue. Un-archiving and hard deletion: OQ-22. |
| Venue | Never deleted independently of its event. |
| Zone | Deletable only if no table and no preference references it (`RESTRICT` → `ConflictError`). |
| Table | Deletable only if never referenced by an assignment, pin or lock; otherwise **deactivate**. |
| Guest | Deletable only if never assigned in any plan; cascades to memberships, preferences and constraints. Otherwise set `CANCELLED`. |
| Household | Deletable; memberships cascade. |
| Preference, constraint, membership | Deletable (inputs; input-revision bump). |
| Snapshots, runs, baselines, plans, assignments, metrics, publications | **Never deleted** while the event exists (D8). |
| Achievement | Never deleted. |
| Personal-data erasure | Proposed: anonymise `guests.full_name` in place. Snapshots and explanations are pseudonymous (§4.4). Decision: OQ-14. |

All deletions are event mutations (bump statement with `:input_change = 1`).

---

## 14. Gamification persistence strategy

- **Catalogue in code**, versioned (`catalogue_version`). Only completed awards are stored. **Progress is computed on read from facts** (runs, plans, publications) and is not stored.
- **Separate transaction**: awards are evaluated after the triggering transaction commits. A failure is logged and never rolls back or fails the domain action. Awards do not touch `events.revision`.
- **Idempotent** through the partial unique indexes (§6.18).
- **No leaderboards**: no cross-organizer aggregates, tables or indexes (D10).
- **Isolation**: the `(organizer_id, event_id)` FK ensures an event challenge belongs to that event's organizer. Reads are organizer-scoped (BR-ISO-4).
- Archived events produce no new triggering facts, so they receive no new event-challenge awards.
- Event-challenge opt-in: `events.challenges_enabled` (cosmetic for revision purposes), pending OQ-12.

---

## 15. Index and constraint name inventory

Rules (A12):
1. Every `Index` has an explicit name. Prefixes: `ix_` for non-unique, `uqx_` for unique indexes (often partial). `uqx_` cannot collide with convention-generated `uq_` constraint names.
2. Unique constraints, FKs, PKs and CHECKs use `NAMING_CONVENTION`, except the explicitly named FKs listed below. CHECK names in this document are **final** names. Because the `ck` pattern is `ck_%(table_name)s_%(constraint_name)s`, the model passes only the suffix: `name="revision_positive"` produces `ck_events_revision_positive`.
3. A test collects **all** index and constraint names from `Base.metadata`. It asserts they are globally unique and ≤ 63 bytes (V5, V11), and that every FK is covered by an index with matching leading columns (V19).

**Explicit indexes:**

| Table | Index |
|---|---|
| zones | `ix_zones_event_venue` |
| venue_tables | `ix_venue_tables_event_venue`, `ix_venue_tables_event_zone` |
| guests | `ix_guests_event_status` |
| household_members | `ix_household_members_event_household`, `ix_household_members_event_guest` |
| guest_preferences | `uqx_guest_preferences_one_zone`, `uqx_guest_preferences_one_warmth`, `uqx_guest_preferences_companion_pair`, `ix_guest_preferences_event_guest`, `ix_guest_preferences_event_companion`, `ix_guest_preferences_event_zone` |
| seating_constraints | `uqx_seating_constraints_keep_apart_pair`, `uqx_seating_constraints_one_pin`, `uqx_seating_constraints_one_lock`, `ix_seating_constraints_event_guest`, `ix_seating_constraints_event_other_guest`, `ix_seating_constraints_event_table` |
| input_snapshots | `ix_input_snapshots_event_revision` |
| optimization_runs | `ix_optimization_runs_event_started`, `ix_optimization_runs_event_snapshot`, `ix_optimization_runs_status` |
| optimization_run_baselines | `ix_run_baselines_event_plan` |
| seating_plans | `ix_seating_plans_event_snapshot`, `ix_seating_plans_event_derived_from` |
| assignments | `ix_assignments_plan_table`, `ix_assignments_event_guest`, `ix_assignments_event_table` |
| plan_metrics | `ix_plan_metrics_event_plan` |
| plan_publications | `ix_plan_publications_event_plan`, `ix_plan_publications_published_by` |
| gamification_achievements | `uqx_achievements_personal`, `uqx_achievements_event`, `ix_achievements_organizer` |

**Explicitly named FKs** (convention names would exceed 63 bytes):
- `fk_run_baselines_run`;
- `fk_run_baselines_plan`.

Borderline convention names (exactly 63 bytes) must be checked by the V5 test:
- `fk_seating_plans_event_id_optimization_run_id_optimization_runs`;
- `fk_optimization_runs_event_id_input_snapshot_id_input_snapshots`.

Give them explicit names if the test fails.

---

## 16. Validation checklist

Each item needs a test or spike during P1.2 implementation before it is relied on.

| ID | Item | How to validate |
|---|---|---|
| V1 | `UTCDateTime` round-trip; naive input rejected. | Unit test per backend. |
| V2 | Composite FKs enforced (SQLite with `PRAGMA foreign_keys=ON`; PostgreSQL) and preserved by batch migrations. | Cross-event insert expects `IntegrityError`. |
| V3 | Partial unique indexes render on both dialects; autogenerate does not re-detect them. | Migration test + `alembic check`. |
| V4 | `guest_id < other_guest_id` compares consistently (SQLite hex text vs PostgreSQL `uuid`); services canonicalise anyway. | Crafted UUIDs on both backends. |
| V5 | All identifiers ≤ 63 bytes; explicit names where needed. | Metadata test. |
| V6 | Named CHECKs (incl. `Enum` CHECKs) survive Alembic batch operations on SQLite. | Migration test. |
| V7 | No FK cycles between tables (self-reference allowed). | Metadata test using `sqlalchemy.schema.sort_tables_and_constraints` / cycle detection. |
| V8 | Guard/bump/lock statements serialize writers and stabilize reads on both backends. | File-SQLite concurrency test; PostgreSQL once available. |
| V9 | `Enum(native_enum=False)` columns type-check under mypy strict. | mypy + round-trip test. |
| V10 | Snapshot / explanation JSON size and serialization time at configured maximums. | Benchmark with generated test data (tests only). |
| V11 | All index and constraint names globally unique (§15). | Metadata test. |
| V12 | Publication race: concurrent input change vs. publish never yields a non-acknowledged stale publication; concurrent publishes never yield two rows with one sequence. | File-SQLite concurrency test. |
| V13 | Concurrent-solve limit rejects excess requests before any write; limits on time and workers enforced. | Service test with a stub solver. |
| V14 | Cross-table invariants: `REPLAN` ⇔ baseline row; a solver plan's snapshot = its run's snapshot. | Service tests. |
| V15 | One validator for solver and manual plans; each hard constraint has a failing-case test for both paths. | Unit tests. |
| V16 | Excluded-guest items are ignored and reported with reasons. | Unit tests per item type. |
| V17 | Affected-guest computation follows domain §8.3, including repeated required-household closure and one-step companions. | Unit tests. |
| V18 | Canonical snapshot hash is deterministic across runs and backends. | Unit test with permuted inputs. |
| V19 | Every FK is covered by an index with matching leading columns. | Metadata test. |
| V20 | Archived events reject every mutation (incl. runs, manual edits, publication) and allow reads. | API/service tests. |
| V21 | Cosmetic edits increment `revision` only; input edits increment both; runs and manual edits increment neither. | Service tests per operation in §7.3. |

---

## 17. Open database questions

Domain-level questions are OQ-1 … OQ-25 in the domain specification.

| ID | Question | Proposed default |
|---|---|---|
| DQ-1 | PostgreSQL driver (e.g. psycopg 3) and when to add it. | Add with PostgreSQL CI; not before. |
| DQ-2 | UUIDv4 vs UUIDv7. | v4 now. |
| DQ-3 | `JSON` vs `JSONB` on PostgreSQL. | `JSONB` via `with_variant`. |
| DQ-4 | Physical name for the entity Table. | `venue_tables` / `VenueTable`. |
| DQ-5 | Are `starts_at` and `timezone` needed? | Nullable, cosmetic. |
| DQ-6 | *(Moved to OQ-18: size limits.)* | — |
| DQ-7 | Guest contact fields. | Not stored. |
| DQ-8 | Per-preference priority. | Not stored; weights per run. |
| DQ-9 | Reject contradictory hard constraints on write? | Only same-row contradictions (CHECKs); diagnose the rest. |
| DQ-10 | *(Moved to OQ-19: solver limits.)* | — |
| DQ-11 | Revision- vs hash-based staleness. | Input-revision based. |
| DQ-12 | At most one `RUNNING` run per event? | Not enforced. |
| DQ-13 | Database triggers for immutability and capacity. | Deferred. |
| DQ-14 | SQLite WAL / busy timeout locally. | Keep P0 defaults unless issues appear. |
| DQ-15 | PostgreSQL in automated tests. | Needed before production; mechanism undecided. |
| DQ-16 | *(Moved to OQ-22: un-archive / hard delete.)* | — |

---

## 18. Suggested implementation order (for discussion)

Each step: models, one Alembic revision, model import in `alembic/env.py`, constraint tests on SQLite, and the metadata tests (V5, V7, V11, V19) from step 1 onward.

1. Shared types and mixins (`UTCDateTime`, UUID PK, timestamp mixins, enum helper); `organizers`, `events` (both revision counters); guard/bump/lock helpers.
2. `venues`, `zones`, `venue_tables`.
3. `guests`, `households`, `household_members`.
4. `guest_preferences`, `seating_constraints`.
5. `input_snapshots`, `optimization_runs`, `optimization_run_baselines`, `seating_plans`, `assignments`, `plan_metrics`.
6. `plan_publications`.
7. `gamification_achievements`.

The actual P1.2.x breakdown is set at approval.

---

## Appendix A. Review findings traceability

| # | Finding | Addressed in |
|---|---|---|
| 1 | Index name collisions | §3, §4.6, §6.9, §6.10, §15, V11 |
| 2 | Organizer isolation / authentication | §5, DS §4.11 (D25), OQ-8, OQ-21 |
| 3 | Synchronous solve exhaustion | §8.1, DS §4.14 (D26), V13, OQ-19 |
| 4 | Publication staleness race | §11, DS §7.2 (D27), V12 |
| 5 | Manual editing | §9, §6.14, DS §4.7 (D16), V15 |
| 6 | Excluded-guest constraints | §6.11 (`ignored_items`), DS §4.1 (D21), V16 |
| 7 | "Affected" undefined | DS §8.3 (D17), §6.12 (`affected_guest_ids`), V17, OQ-20 |
| 8 | Replan without published plan | §8.2, DS §8.1 (D20) |
| 9 | Warmth scale/objective | §6.5, §6.9, DS §4.4 (D18), OQ-16 |
| 10 | Revision vs cosmetic edits | §7, DS §4.12 (D23), V21 |
| 11 | FK cycle contradiction | §4.7, §6.13, §11, V7 |
| 12 | Missing guest_id indexes | §6.9, §6.10, V19 |
| 13 | Archived rule only in DB | DS §4.13 (D22), §13, V20 |
| 14 | Seat assumption | DS §4.2 (D19), OQ-17 |
| 15 | Use-case catalogue | DS §5, §7.3 |
| 16 | Size limits | §8.1, DS BR-LIM-4, OQ-18 |
| 17 | "No personal data" overstated | §4.4 |
| 18 | Timestamp inconsistency | §4.2 |
| 19 | 404 labelled confirmed | §5 (now Proposed) |
| 20 | Per-plan solver status | DS BR-SOL-3, §6.14 |
| 21 | Harmony formula version | DS BR-HM-3, §6.16 |
| 22 | Personal progress / repeatable | DS §9, §14, OQ-12 |
| 23 | Optional expected sequence | §11 (replaced by mandatory `expected_revision`) |
| 24 | Canonical hashing | §6.11, V18 |
| 25 | Abandoned runs | §8.5 |
| 26 | Table label drift | §10.1 |
