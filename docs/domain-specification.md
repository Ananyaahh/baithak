# Baithak — P1.1 Domain Specification

| | |
|---|---|
| **Version** | 1.5 |
| **Status** | Draft for approval. Becomes binding for P1.2 implementation once approved. |
| **Date** | 2026-12-18 |
| **Companion document** | [`database-design.md`](database-design.md) (P1.2 — Database Architecture v1.1) |
| **Builds on** | P0 backend foundation (`backend/`, commit `14b1085`): FastAPI app factory, settings, error contract, SQLAlchemy/Alembic setup, health endpoints |

This document defines **what** Baithak models and the rules it must enforce. The
companion database document defines **how** that is persisted. Where the two
overlap they must agree; any divergence is a defect in the documents.

Conventions:

- **Confirmed**: an approved product or architecture decision. Do not change it without a new decision.
- **Proposed**: the recommended interpretation of a confirmed decision whose detail was not specified. It can be implemented, but must be confirmed.
- **Open**: an unresolved question, listed in §11 with a proposed default. It must not be decided silently in code.

### Change log

| Version | Change |
|---|---|
| 1.1 | Initial P1.1 specification. |
| 1.2 | Applied architectural review findings #1–#26 and review decisions D16–D27: manual plan edits, affected-guest policy, warmth scale, seat assumption, replanning baseline rule, excluded-guest rule, archived events, two revision counters, organizer-scoped access, solver limits, transaction-safe publication. Added a use-case catalogue and per-plan solver status. |
| 1.3 | P2 closure decisions D28–D32: table-lock semantics confirmed (resolves OQ-1); optimization and manual plans with zero included guests are rejected (BR-INC-3); provisional solver and event-size limits and the `solver_busy` response (§4.14; OQ-18 and OQ-19 partly resolved); warmth optimization and alternative-plan generation deferred. |
| 1.4 | P3.1 solver objective: added BR-SP-8 (Proposed) and the companion document [`solver-objective.md`](solver-objective.md). |
| 1.5 | P3.2 solver execution: BR-SOL-7 (Proposed). |

---

## 1. Product definition

Baithak is a **constraint-based event seating optimization platform**. An
organizer describes an event (venue layout, guests, households, hard
constraints and soft preferences). Baithak computes seating plans with a
constraint solver (Google OR-Tools CP-SAT). It explains every assignment from
the actual result, diagnoses why a plan is impossible when it is, lets the
organizer adjust a plan by hand under the same rules, and re-plans after
changes while keeping guest movement to a minimum.

---

## 2. Confirmed decisions

### 2.1 Product decisions

| ID | Decision |
|---|---|
| D1 | One **organizer** can manage multiple events. |
| D2 | **Guest records are event-scoped.** The same person invited to two events is two independent guest records. There is no cross-event guest identity in the MVP. |
| D3 | Each guest belongs to **at most one household per event**. |
| D4 | **Manual table locking** is supported. |
| D5 | One optimization request can produce **up to three valid alternative seating plans**. |
| D6 | Only an **explicitly published** plan is official. Generating or editing a plan never publishes it. |
| D7 | **Replanning creates a new version.** It never modifies an existing plan. |
| D8 | **Previous seating plans are preserved**, including superseded and never-published ones. |
| D9 | **Hybrid gamification**: personal progress plus optional event challenges. |
| D10 | **No global leaderboards** in the MVP. |

### 2.2 Carried over from the approved P0 architecture

| ID | Decision |
|---|---|
| D11 | Seating is **per table**, not per seat, in the MVP. |
| D12 | Warmth: tables have a warmth level; guests have a warmth sensitivity; warmth applies only to events marked as **winter events**. Scale and nature are fixed by D18. |
| D13 | Replanning keeps guests in place as a **strong soft objective** by default. Freezing unaffected guests (D17) and capping moves are optional per-run modes. |
| D14 | State changes such as publication are explicit organizer actions; nothing is activated automatically. |
| D15 | Optimization runs **synchronously** within the request in the initial implementation, under the limits in D26. |

### 2.3 Review decisions (2026-12-17)

| ID | Decision |
|---|---|
| D16 | **Manual seating edits are allowed.** Every manually edited plan must pass **the same hard-constraint validation** as a solver-generated plan (§4.7, §4.8). |
| D17 | **Affected guests** for replanning are defined by changed guest inputs, changed household membership, changed constraints, and dependencies involving those guests. The exact policy is in §8.3. |
| D18 | **Warmth scale: 0 = coldest, 3 = warmest.** Warmth suitability is a **soft preference only**, never a hard constraint. The scoring formula is Open (OQ-16). |
| D19 | **One guest occupies one seat** in the MVP. Variable seat weights and accessible-seat capacity are future considerations (OQ-17). |
| D20 | **Replanning without a published baseline is rejected** with HTTP 422. |
| D21 | Constraints and preferences involving **excluded guests are ignored** for that run, and the ignored items are **reported** (§4.1). |
| D22 | **Archived events are read-only** (§4.13). |
| D23 | **Every event mutation requires `expected_revision`**, including name and label edits. Only optimization-input changes increment the **input revision** (§4.12). |
| D24 | **No circular foreign keys** in the schema (database design §4.7). |
| D25 | Data access is **organizer-scoped**. **Authentication is mandatory before any shared deployment** (§4.11). |
| D26 | Solver **time limits, worker limits and maximum concurrent solves** are configurable (§4.14). |
| D27 | Publication validates revisions **transaction-safely**, so a stale check cannot be bypassed by a concurrent change (§7.2). |

### 2.4 P2 closure decisions (2026-12-17)

| ID | Decision |
|---|---|
| D28 | **Table-lock semantics (BR-HC-7) are confirmed** as proposed in OQ-1: a locked table keeps exactly its lock-reference guests who are still included; nobody else is added, none of them leaves, and seats freed by excluded guests stay empty. Initial runs have no lock reference, so locks have no effect on them. A manual edit uses its base plan as the lock reference. A lock that cannot hold makes the problem infeasible (§8.5). The hard-constraint numbering is unchanged. |
| D29 | **No included guests.** An optimization request or manual-plan creation whose snapshot has zero included guests is rejected with HTTP 422, reason `no_included_guests` (BR-INC-3). Attendance is never changed and invited guests are never included to avoid this. The standalone solver may still treat an empty input as a valid empty solution. |
| D30 | **Provisional solver and event-size limits** and the concurrent-solve response (§4.14). The values are provisional until benchmarks exist (OQ-18, OQ-19). Requests above a limit are rejected; values are never capped silently. |
| D31 | **Warmth optimization is deferred** until its scoring formula is decided (OQ-16 stays open). |
| D32 | **Alternative-plan generation is deferred**, including how different alternatives must be (OQ-4 stays open). |

---

## 3. Core entities

All entities except `Organizer` and `GamificationAchievement` are
**event-scoped**: they belong to exactly one event and may only reference
entities of the same event (BR-ISO-1). Every event belongs to exactly one organizer.

| Entity | Purpose | Key relationships and cardinalities |
|---|---|---|
| **Organizer** | A person who owns and manages events. | 1 Organizer : N Events; 1 : N GamificationAchievements. |
| **Event** | One occasion to be seated. Unit of isolation, revision tracking, archiving and publication. | N : 1 Organizer. 1 : 1 Venue (OQ-3). 1 : N Guests, Households, preferences, constraints, runs, plans, publications. |
| **Venue** | The physical layout of an event. | 1 : 1 Event (Proposed, OQ-3). 1 : N Zones, Tables. |
| **Zone** | A named area of the venue. | N : 1 Venue. 1 : N Tables. Target of preferred-zone preferences. |
| **Table** | A seating unit with a capacity of seats (D19). | N : 1 Venue; N : 0..1 Zone. Capacity, accessible flag, warmth level 0–3 (D18), active flag. |
| **Guest** | One person attending this event; occupies one seat (D19). | N : 1 Event. 0..1 HouseholdMember. 1 : N preferences; referenced by constraints and assignments. |
| **Household** | A group of guests (family, party). | N : 1 Event. 1 : N HouseholdMembers. Grouping rule: required (hard) or none. |
| **HouseholdMember** | Membership of one guest in one household. | Guest 1 : 0..1 HouseholdMember (D3); Household 1 : N. |
| **GuestPreference** | A **soft** wish: preferred zone, companion, warmth sensitivity. | N : 1 Guest; may reference a Zone or a companion Guest. |
| **SeatingConstraint** | An organizer-defined **hard** rule: keep-apart, pin guest to table, lock table. | References Guests and/or a Table of the same event. |
| **OptimizationRun** | One execution of the solver: input snapshot, parameters, execution status, solver status, diagnosis, ignored items. | N : 1 Event. 0..1 baseline plan (replanning). 1 : 0..3 SeatingPlans. |
| **SeatingPlan** | One immutable, valid seating arrangement (a "version"), produced by the **solver** or by a **manual edit**. | N : 1 Event. Solver plan: N : 1 OptimizationRun. Manual plan: N : 1 base SeatingPlan. 1 : N Assignments, PlanMetrics. |
| **Assignment** | One guest at one table within one plan, with its grounded explanation. | N : 1 SeatingPlan; references one Guest and one Table. One per guest per plan. |
| **PlanMetric** | One measured outcome of a plan (preference satisfaction, stability counts). | N : 1 SeatingPlan. Source of the Harmony Meter. |
| **PlanPublication** | A record that a plan became the official plan of its event. | N : 1 Event; N : 1 SeatingPlan. Ordered history; the latest is current. |
| **GamificationAchievement** | An award earned by an organizer (personal progress or event challenge). | N : 1 Organizer; N : 0..1 Event (must be the organizer's own). |

Persistence-supporting tables that are not domain entities (input snapshots,
run–baseline links) are defined in the database design.

---

## 4. Business rules

### 4.1 Attendance and inclusion

- **BR-ATT-1** A guest has exactly one attendance state: `INVITED`, `CONFIRMED`, `DECLINED` or `CANCELLED`.
- **BR-ATT-2** By default only **`CONFIRMED`** guests are **included** in a plan. All other guests are **excluded**.
- **BR-ATT-3** Including `INVITED` guests is an explicit option (Proposed, OQ-5). `DECLINED` and `CANCELLED` guests are always excluded.
- **BR-ATT-4** Changing attendance is an optimization-input change (BR-REV-4). A guest who cancels after publication remains in the published plan's history; that plan becomes stale (§7).
- **BR-INC-1 (D21)** Any hard constraint or soft preference that involves an excluded guest is **ignored** for that run or manual edit:
  - a keep-apart constraint where either guest is excluded;
  - a pin of an excluded guest;
  - a companion preference held by, or naming, an excluded guest;
  - a preference of an excluded guest;
  - household grouping counts only included members (BR-HC-3);
  - a table lock keeps only those baseline guests who are still included (§8.5).
- **BR-INC-2** Every ignored item is **reported** with the run or manual plan: item type, item ID, reason (e.g. `GUEST_EXCLUDED`). Proposed: warmth preferences of a non-winter event are reported the same way with reason `NOT_WINTER_EVENT`.
- **BR-INC-3 (D29)** An optimization request, or the creation of a manual plan, whose snapshot contains **no included guests** is rejected with HTTP 422 and reason `no_included_guests`. Nothing is stored.

### 4.2 Seats and capacity

- **BR-SEAT-1 (D19)** One guest occupies exactly one seat. A table's capacity is its number of seats.
- **BR-SEAT-2** Variable seat weights (e.g. wheelchair space, infants) and a separate accessible-seat capacity per table are **not** modeled in the MVP (OQ-17).

### 4.3 Hard constraints (must never be violated)

- **BR-HC-0** A seating plan exists only if **every** hard constraint holds. This applies equally to solver-generated and manually edited plans (D16). Every plan is checked by the plan validator (§4.8) before it is stored.
- **BR-HC-1 Every included guest is seated exactly once.**
- **BR-HC-2 Capacity.** The number of guests at a table never exceeds its capacity. Inactive tables have no usable capacity.
- **BR-HC-3 Required household grouping.** If a household's grouping is *required*, all of its included members sit at the same table.
- **BR-HC-4 Keep-apart.** Two guests under a keep-apart constraint never share a table.
- **BR-HC-5 Accessibility.** A guest who requires accessible seating is seated only at an accessible table.
- **BR-HC-6 Pinned assignment.** A pinned guest is seated at the pinned table.
- **BR-HC-7 Table lock.** A locked table keeps its guest set relative to a baseline (replanning, §8.5) or base plan (manual edit, §4.7). Semantics: §8.5 (D28).

All hard constraints are subject to BR-INC-1.

### 4.4 Soft preferences (optimization objectives)

- **BR-SP-1 Preferred zone**: seat the guest at a table in their preferred zone.
- **BR-SP-2 Companion**: seat the guest at the same table as the named companion. The preference is directional; a mutual wish is two preferences.
- **BR-SP-3 Warmth suitability (D18)**: tables have a warmth level from **0 (coldest) to 3 (warmest)**. Guests may have a warmth sensitivity (range Proposed 1–3; absence = not sensitive). For winter events, more sensitive guests should get warmer tables. It is **soft only**: it never makes a plan invalid. For non-winter events it has no effect. The scoring formula is Open (OQ-16). If all active tables share one warmth level, the term cannot change the result.
- **BR-SP-4 Seating stability**: when replanning, keep guests at their baseline table (D13).
- **BR-SP-5** Soft preferences never override hard constraints. An unsatisfied preference is a normal outcome, not an error.
- **BR-SP-6** Feasibility, preference satisfaction and stability are reported as **separate measurable outcomes** (PlanMetrics); they are never collapsed into one number that hides one of them.
- **BR-SP-7** The weights used to balance soft preferences are a run parameter and are recorded on the run.
- **BR-SP-8** Proposed (P3.1): the objective is a weighted integer sum of preferred-zone rewards (per preference), companion rewards (per unordered guest pair, so a mutual wish counts once) and a stability penalty (per guest moved from a baseline table that no single hard constraint forbids for that guest; such rule-forced moves are free, while moves necessary only through a combination of constraints are penalized, which does not change the optimal plan). Provisional default weights are 10 / 10 / 30. Formulation, scaling and the reported breakdown are in [`solver-objective.md`](solver-objective.md).

Whether a non-required household should *prefer* to sit together is Open (OQ-2).

### 4.5 Execution and solver status

- **BR-SOL-1** A run has an **execution status**: `RUNNING`, `SUCCEEDED`, `FAILED`.
- **BR-SOL-2** A `SUCCEEDED` run records exactly one **solver status** for its primary solve:

  | Solver status | Meaning | Plans stored |
  |---|---|---|
  | `OPTIMAL` | Best plan found and proven best for the configured objective. | 1–3 |
  | `FEASIBLE` | A valid plan found; optimality not proven within the time limit. | 1–3 |
  | `INFEASIBLE` | Proven that no plan satisfies all hard constraints. | 0 (diagnosis stored) |
  | `UNKNOWN` | Time limit reached without a plan and without an infeasibility proof. | 0 |

- **BR-SOL-3** Each **solver-generated plan** carries its own solver status (`OPTIMAL` or `FEASIBLE`), because alternatives come from additional solves. Manual plans have no solver status.
- **BR-SOL-4** `UNKNOWN` is never presented as "impossible". The user is told the solver ran out of time.
- **BR-SOL-5** A CP-SAT `MODEL_INVALID` result is a defect in Baithak, not a solver status. The run is `FAILED` and reported as an internal error.
- **BR-SOL-6** For `INFEASIBLE`, the run stores a diagnosis naming the conflicting constraints. If the diagnosis is not proven minimal, it says so.
- **BR-SOL-7** Proposed (P3.2): until they are built, an optimization request is rejected with 422 `not_supported`, before the run is stored, if it asks for:
  - a stability mode other than `SOFT` (affected guests, §8.3);
  - more than one plan (alternatives, D32).

  Such options are never silently ignored. Until the diagnosis exists, `INFEASIBLE` runs store no diagnosis.

### 4.6 Alternative plans (D5)

- **BR-ALT-1** A run returns 0–3 plans. Every returned plan satisfies all hard constraints.
- **BR-ALT-2** Alternatives are ranked (1 = best objective). How different alternatives must be is Open (OQ-4).
- **BR-ALT-3** If fewer distinct valid plans exist or are found in time, fewer are returned. Baithak never pads with duplicates or invalid plans.

### 4.7 Manual edits (D16)

- **BR-MAN-1** An organizer may create a new plan by **editing an existing stored plan** of the event (the **base plan**): moving guests between tables. The result is a **new immutable plan version** with source `MANUAL` (solver-generated plans have source `SOLVER`). The base plan is unchanged.
- **BR-MAN-2** The edited plan is validated against the event's **current** inputs (current input revision) by the same validator as solver output (§4.8). Any violation rejects the edit with HTTP 422 and the list of violations; nothing is stored.
- **BR-MAN-3** The included guest set is computed from current inputs using the base plan's inclusion option (OQ-5). Guests in the base plan who are no longer included are dropped and reported. Newly included guests who are not in the base plan must be placed by the edit; otherwise BR-HC-1 fails.
- **BR-MAN-4** Pins apply to manual edits. A table lock is evaluated relative to the base plan, so editing a locked table requires removing the lock first (follows from D16 and BR-HC-7; D28).
- **BR-MAN-5** Manual plans have no solver status and no objective value. Their metrics, explanations and Harmony Meter are computed by the same evaluators as solver plans. Explanations state that an assignment was placed manually or carried over from the base plan.
- **BR-MAN-6** A manual plan is never published automatically. It can be published and can serve as a replanning baseline like any other plan.
- **BR-MAN-7** Creating a plan from scratch without a base plan is Open (OQ-23).

### 4.8 Plan validation

- **BR-VAL-1** One **plan validator** checks BR-HC-1…7 against the input snapshot the plan is based on. It is used for every solver-generated plan (before storage) and every manual edit.
- **BR-VAL-2** The validator returns a list of violations: rule code, involved guest IDs and table IDs. A solver plan that fails validation is an internal error (nothing stored, run `FAILED`). A manual edit that fails is a user error (HTTP 422).

### 4.9 Explanations

- **BR-EXP-1** Every explanation is derived from the **stored result and the plan's input snapshot**: which constraints and preferences the assignment satisfies or does not satisfy.
- **BR-EXP-2** Explanations state facts ("seated in preferred zone: yes"), not invented causes, unless that cause was computed.
- **BR-EXP-3** For a plan whose own solver status is `FEASIBLE`, explanations state that a better plan may exist.
- **BR-EXP-4** Counterfactual answers ("why not table X?") are given only if computed by an actual re-solve. Not in the MVP unless approved.

### 4.10 Harmony Meter

- **BR-HM-1** The Harmony Meter summarizes a plan's **soft** outcomes. It is computed only from stored PlanMetrics.
- **BR-HM-2** It never overrides or masks feasibility. It exists only for stored (therefore valid) plans, never for `INFEASIBLE` or `UNKNOWN` runs.
- **BR-HM-3** Its formula is versioned. Every Harmony value is returned **together with its formula version**. The formula is Open (OQ-6).

### 4.11 Access and isolation (D25)

- **BR-ISO-1** Every event-scoped record references only records of the same event. A request for event A can never read or modify data of event B.
- **BR-ISO-2** All data access is **organizer-scoped**: every event-scoped request resolves the event *within the requesting organizer's events*. Another organizer's event is indistinguishable from a non-existent one (Proposed: HTTP 404).
- **BR-ISO-3** **Authentication is mandatory before any shared deployment** (any deployment reachable by more than the local developer). Without it, organizer scoping cannot be enforced. The mechanism is Open (OQ-8). How the organizer is identified in local development before authentication exists is Open (OQ-21).
- **BR-ISO-4** Gamification data is visible only to its own organizer (D10).

### 4.12 Revisions and concurrency (D23)

- **BR-REV-1** Every event has two counters:
  - **revision**: the concurrency token for all event mutations;
  - **input revision**: identifies the version of the optimization inputs and is used for staleness.
- **BR-REV-2** **Every event mutation** must carry `expected_revision`. A mismatch is rejected with HTTP 409 (`ConflictError`) and returns the current revision. Event mutations are all writes on an existing event listed in the use-case catalogue (§5), including name and label edits, archiving, publication, optimization requests and manual edits.
- **BR-REV-3** **Configuration changes, archiving and publication increment the revision.** Optimization requests and manual edits only create history records: they require a matching `expected_revision` but do not increment either counter.
- **BR-REV-4** The **input revision** is incremented, together with the revision, by changes to optimization inputs:
  - `is_winter_event`;
  - creating or deleting zones, tables, guests, households, household memberships, preferences and constraints;
  - table capacity, accessibility, warmth level, active flag and zone;
  - guest attendance status and accessibility requirement;
  - household grouping rule;
  - any change to a preference or constraint.
- **BR-REV-5** Cosmetic changes increment the revision only: event name, start time, time zone and challenge opt-in; venue and zone names; table labels; guest names; household names.
- **BR-REV-6** Successful mutations return the new revision.

### 4.13 Archived events (D22)

- **BR-ARC-1** Archiving is an explicit event mutation (requires `expected_revision`; increments the revision).
- **BR-ARC-2** An archived event is **read-only**. Every mutation, including optimization requests, manual edits and publication, is rejected with HTTP 409. All reads remain available, including the published plan and history. The only write after archiving is finalizing a run that was already solving (BR-ARC-3).
- **BR-ARC-3** Proposed: if an event is archived while a run is solving, the run is finalized as `FAILED` (reason `EVENT_ARCHIVED`) and its plans are not stored (OQ-25).
- **BR-ARC-4** Un-archiving and hard deletion of events are Open (OQ-22).

### 4.14 Solver resource limits (D26)

- **BR-LIM-1** These are configurable settings: the default and maximum solve time limit, the default and maximum CP-SAT workers per solve, and the maximum number of concurrent solves.
- **BR-LIM-2** A request asking for more than the maximum time limit or more than the maximum number of workers is rejected with HTTP 422. Requested values are never capped silently (D30). A request that omits them gets the default time limit and the default worker count (1, for reproducibility).
- **BR-LIM-3** When the concurrent-solve limit is reached, a new optimization request is rejected immediately with HTTP 503, error code `solver_busy` and a `Retry-After` header; it is not queued (D30). The limit is per process.
- **BR-LIM-4** Event size limits (guests, tables, preferences, constraints, table capacity) are configurable and checked when an optimization is requested; exceeding one is rejected with HTTP 422, reason `limit_exceeded`.
- **BR-LIM-5** Provisional values (D30), to be replaced from benchmarks (OQ-18, OQ-19): default solve time 10 s, maximum 30 s; default workers 1, maximum 4; 2 concurrent solves per process; 200 guests, 50 tables, table capacity 20, 400 preferences and 400 constraints per event.

---

## 5. Use-case catalogue

Only operations implied by the confirmed decisions are listed. "Rev" = increments
revision; "Input rev" = increments input revision. Every write on an existing
event requires `expected_revision` (BR-REV-2) and is rejected for archived events
(BR-ARC-2). Creating an event is the only write without `expected_revision`.

| Use case | Kind | Rev | Input rev | Notes |
|---|---|---|---|---|
| Create event | create | — | — | Starts at revision 1, input revision 1. |
| Edit event name / start time / time zone / challenge opt-in | config | ✓ | — | Cosmetic. |
| Toggle winter event | config | ✓ | ✓ | |
| Archive event | config | ✓ | — | Event becomes read-only. |
| Edit venue name, zone names, table labels | config | ✓ | — | Cosmetic. |
| Create/delete zones and tables; edit table capacity, accessibility, warmth, active flag, zone | config | ✓ | ✓ | Deletion rules: database design §13. |
| Create/delete guests; change attendance or accessibility | config | ✓ | ✓ | |
| Edit guest name | config | ✓ | — | Cosmetic. |
| Create/delete households; change grouping rule; add/remove members | config | ✓ | ✓ | |
| Edit household name | config | ✓ | — | Cosmetic. |
| Create/edit/delete preferences and constraints (incl. pins and locks) | config | ✓ | ✓ | |
| Request optimization (initial) | history | — | — | Subject to solver limits (§4.14). |
| Request replanning | history | — | — | Baseline = current published plan; none → 422 (D20). |
| Create manual plan from a base plan | history | — | — | Validated (§4.7). |
| Publish a plan | publication | ✓ | — | §7.2. |
| View runs, plans, assignments, explanations, metrics, Harmony, diff to baseline/base, ignored items, publication history | read | — | — | Allowed for archived events. |
| View own achievements | read | — | — | |

---

## 6. Optimization run lifecycle

```
request (expected_revision) ──► limits checked (§4.14)
   ──► input snapshot at input revision R; excluded-guest items ignored + recorded (BR-INC)
   ──► run stored as RUNNING
   ──► pre-checks ──(definite conflict)────────────► SUCCEEDED / INFEASIBLE + diagnosis
   ──► CP-SAT solve (time limit, worker limit)
         ├─ OPTIMAL / FEASIBLE ─► alternatives ─► validator ─► 1–3 plans stored ─► SUCCEEDED
         ├─ INFEASIBLE ─────────► diagnosis stored ─────────────────────────────► SUCCEEDED
         ├─ UNKNOWN ────────────► no plans ─────────────────────────────────────► SUCCEEDED
         └─ MODEL_INVALID / validator failure / error ─────────────────────────► FAILED
```

- A run records the input revision R of its snapshot, its parameters, its statuses, its timing and its ignored items.
- Runs and plans are never modified after they are finalized.
- A request with no included guests (BR-INC-3) or over a limit (§4.14) is rejected before the run is stored.
- A run left `RUNNING` by a crashed process is reported as abandoned and finalized as `FAILED` with reason `ABANDONED` (database design §8.5).

---

## 7. Seating-plan lifecycle and publication

### 7.1 States

A plan's content never changes. Its **state** is derived:

| State | Definition |
|---|---|
| **Candidate** | Stored, never published. |
| **Published (current)** | The plan of the event's latest publication. At most one per event. |
| **Previously published** | Was published, then superseded. |
| **Stale** (orthogonal flag) | The input revision of the plan's snapshot is lower than the event's current input revision. Cosmetic changes never make a plan stale. |

```
 solver run ─┐
             ├─► Candidate ──publish──► Published ──publish another──► Previously published
 manual edit ┘        │                     │
                      └── input change ─────┴──► stale flag (content unchanged)
```

### 7.2 Publication rules

- **BR-PUB-1** Publishing is an explicit organizer action on one stored plan of the event (D6). It requires `expected_revision` and increments the revision.
- **BR-PUB-2** Publishing is atomic. The new publication becomes current in one transaction; there is never a moment with zero or two current plans.
- **BR-PUB-3 (D27)** The checks for revision match, not-archived and staleness are made **in the same atomic step that records the publication**. A concurrent input change either happens before (and is seen) or waits until after.
- **BR-PUB-4** Every publication is kept as history: plan, time, publisher, and the event's revision and input revision at that moment.
- **BR-PUB-5** A stale published plan **remains official** until another plan is published, and is flagged as stale.
- **BR-PUB-6** Whether a stale plan may be published (proposed: only with explicit acknowledgement, recorded on the publication) and whether an event can be unpublished are Open (OQ-9, OQ-10).
- **BR-PLAN-1** Plans are never deleted while their event exists (D8).

---

## 8. Replanning

### 8.1 Baseline

- **BR-RP-1** The baseline of a replanning run is the event's **current published plan**.
- **BR-RP-2 (D20)** If the event has no published plan, the replanning request is rejected with **HTTP 422**.
- **BR-RP-3** Choosing a different stored plan as an explicit baseline is Open (OQ-11).

### 8.2 Behavior

- The result is a **new run with new plan versions** (D7). The baseline and all earlier plans remain unchanged (D8).
- Stability modes (D13), recorded on the run:
  - `SOFT` (default): stability is a strong soft objective;
  - `FREEZE_UNAFFECTED`: every guest who is not affected (§8.3) must stay at their baseline table (hard for this run);
  - `MAX_MOVES`: at most *n* guests are *moved* (§8.4).
- Pins always apply (BR-HC-6).
- Each new plan shows its difference from the baseline (guest, from-table, to-table, movement category).

### 8.3 Affected guests (D17)

Changes are determined by comparing the baseline plan's input snapshot with the
new run's input snapshot. A guest is **affected** if at least one of these holds:

1. **Changed guest inputs**: the guest is newly included, or their accessibility requirement or any of their own preferences (zone, companion, warmth) was added, removed or changed.
2. **Changed household membership**: the guest joined, left or changed household, or the grouping rule of their household changed.
3. **Changed constraints**: a keep-apart constraint naming the guest, or a pin of the guest, was added, removed or changed.
4. **Dependencies**:
   - every included member of a **required** household that contains an affected guest (applied repeatedly until no new guest is added, because such a household moves as one group);
   - every guest who holds a **companion** preference naming an affected guest, and every companion named by an affected guest (one step, not repeated).

Proposed addition (OQ-20): guests whose baseline table had its capacity, active flag, accessibility, zone or warmth changed are also treated as affected. Without this, `FREEZE_UNAFFECTED` can make otherwise solvable replans infeasible.

The affected set is computed for every replanning run and reported. In `SOFT` and `MAX_MOVES` modes it is informational only.

### 8.4 Movement accounting (PlanMetrics)

| Category | Definition |
|---|---|
| **kept** | Same table as in the baseline. |
| **forced move** | Different table, because the baseline table is inactive in the new snapshot, the guest now requires accessibility the table lacks, or the guest is now pinned to a different table. |
| **moved** | Different table for any other reason (including capacity reductions, where choosing who moves is an optimization decision). |
| **newly seated** | Not in the baseline, included now. |
| **removed** | In the baseline, excluded now. Not counted as a move. |

`MAX_MOVES` limits **moved** guests only.

### 8.5 Table locking (D4)

Confirmed semantics (D28): a **locked table keeps exactly its baseline guest set**
(still-included guests only, BR-INC-1). None of them move away and nobody else is
added. Seats freed by excluded guests stay empty. In a manual edit, the base
plan takes the role of the baseline (BR-MAN-4). A lock has no effect on an
initial run, which has no baseline. A lock that cannot hold (e.g. the table was
deactivated or a locked guest now needs accessibility) makes the run infeasible,
with a diagnosis naming the lock.

---

## 9. Gamification (D9, D10)

- **Personal progress**: an organizer earns achievements for their own milestones. Progress toward an achievement is **computed from recorded facts** (runs, plans, publications); only completed awards are stored.
- **Event challenges**: optional per-event goals for an organizer, enabled per event (Proposed opt-in flag, OQ-12).
- **No global leaderboards** and no cross-organizer comparison in the MVP.
- Achievement and challenge definitions live in code and are versioned.
- Proposed: gamification has no effect on optimization, ranking, feasibility or the Harmony Meter.
- The achievement and challenge catalogue, whether achievements can repeat, and visibility rules are Open (OQ-12).

---

## 10. Out of scope and future considerations

Out of scope for the MVP:
- seat-level positions;
- reusable venue templates (OQ-3);
- cross-event guest identity;
- asynchronous/background optimization;
- global leaderboards;
- multi-organizer collaboration on one event;
- the frontend (separate phase).

Future considerations (not designed, recorded so they are not forgotten):
- variable seat weights and accessible-seat capacity (OQ-17);
- background solving with queues;
- per-organizer solve quotas (OQ-19).

---

## 11. Open questions

Each must be decided before the dependent feature is implemented. The proposed
default is what the database design assumes.

| ID | Question | Proposed default | Affects |
|---|---|---|---|
| OQ-1 | *(Resolved by D28: a lock keeps the baseline (or base-plan) guest set that is still included; no effect on initial runs; §8.5, BR-MAN-4.)* | — | — |
| OQ-2 | Is "household prefers to sit together" a soft preference? | Not in the MVP; only *required* / *none*. | Households, solver |
| OQ-3 | Venue owned by one event, or reusable per organizer? | One venue per event. | Venue tables |
| OQ-4 | How different must alternative plans be? | At least *k* guests at a different table than every better-ranked plan; *k* a run parameter. | Solver |
| OQ-5 | Is including `INVITED` guests an option, and where is it set? | Per-run option, default off. Manual plans inherit the base plan's setting. | Runs, manual edits |
| OQ-6 | Harmony Meter formula and scale. | Weighted preference-satisfaction ratios, 0–100, versioned; computed on read. | Metrics, API |
| OQ-7 | Several preferred zones per guest? Several companions? | One preferred zone; several companions. | Preferences |
| OQ-8 | Authentication mechanism. (Being mandatory before shared deployment is decided, D25.) | Undecided. | API, isolation |
| OQ-9 | May a stale plan be published? | Only with explicit acknowledgement, recorded on the publication. | Publication |
| OQ-10 | Can an event be unpublished? | Not in the MVP. | Publication |
| OQ-11 | Can an explicitly chosen non-published plan be a replanning baseline? | Not in the MVP; baseline is the published plan (D20). | Replanning |
| OQ-12 | Gamification catalogue, repeatable achievements, event-challenge opt-in, visibility. | Catalogue in code; one-time achievements; opt-in flag per event; visible to own organizer only. | Gamification |
| OQ-13 | What counts as a "version"? | Every stored plan (solver or manual) gets its own event-wide version number. | Plans |
| OQ-14 | Personal-data erasure for guests who appear in preserved plans. | Anonymise the guest record in place; plans and snapshots contain no names. | Retention |
| OQ-15 | *(Resolved by D23: cosmetic edits increment the revision but not the input revision.)* | — | — |
| OQ-16 | Warmth scoring formula, and the guest sensitivity range. | Sensitivity 1–3; formula undecided. | Solver, metrics |
| OQ-17 | Variable seat weights and accessible-seat capacity (future). | Not in MVP (D19). | Tables, solver |
| OQ-18 | Event size limits (guests, tables, preferences, constraints; maximum table capacity). | Configurable; provisional values in BR-LIM-5 (D30), to be replaced from benchmarks. | Validation, performance |
| OQ-19 | Solver limit values; HTTP status and error code when the concurrency limit is hit; per-organizer quotas. | Status and code decided (D30): HTTP 503, `solver_busy`, `Retry-After`. Values provisional (BR-LIM-5) until benchmarks. No quotas in MVP. | API, operations |
| OQ-20 | Should guests at tables whose attributes changed count as affected (§8.3)? | Yes. | Replanning |
| OQ-21 | How is the organizer identified in local development before authentication exists? | Undecided. | API |
| OQ-22 | Un-archiving and hard deletion of events. | Neither in the MVP. | Lifecycle |
| OQ-23 | Manual plans without a base plan (seating from scratch). | Not in the MVP. | Manual edits |
| OQ-24 | *(Reserved; intentionally unused.)* | — | — |
| OQ-25 | What happens to a run whose event is archived during the solve? | Run `FAILED` with reason `EVENT_ARCHIVED`; no plans stored. | Runs |

---

## 12. Changes relative to the approved P0 architecture proposal

P0 code contains no domain models; this table compares with the P0 *proposal*.

| Area | P0 proposal | This specification |
|---|---|---|
| Ownership | No organizer | `Organizer` owns events (D1); organizer-scoped access (D25) |
| Venue | Layout columns on the event | Normalized `Venue` → `Zone` → `Table` |
| Household membership | `guest.household_id` | `HouseholdMember`, at most one per guest (D3) |
| Pins | `guest.pinned_table_id` | `SeatingConstraint` of type pin; table lock added (D4) |
| Runs vs plans | One plan per solve attempt | `OptimizationRun` produces 0–3 plans (D5) |
| Manual changes | Not allowed (pins + replan only) | Manual edits allowed with the same validation (D16) |
| Activation | `is_active` flag on plan | Explicit `PlanPublication` with history (D6, D27) |
| Metrics | JSON on plan | `PlanMetric` rows |
| Statuses | Included `MODEL_INVALID` | Four solver statuses plus execution status; `MODEL_INVALID` is an internal error |
| Concurrency | Not specified | Revision plus input revision (D23) |
| Gamification | Not present | Added (D9, D10) |
