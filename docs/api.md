# Baithak — Backend API (v1)

| | |
|---|---|
| **Status** | P3.4. Optimization runs (P3.3); plan retrieval and publication (P3.4). |
| **Base path** | `/api/v1` (`BAITHAK_API_V1_PREFIX`) |
| **Interactive schema** | `/docs` (Swagger UI) and `/openapi.json` while the server runs |

## 0. Quick reference for frontend integration

### 0.1 Starting the backend (local)

Run from `backend/`. Settings are read from the process environment, then from
`backend/.env` if one exists in the working directory (copy `.env.example`).

```bash
cd backend
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt -e .   # first time only
BAITHAK_DATABASE_URL=sqlite:///./db.sqlite3 .venv/bin/alembic upgrade head   # create/upgrade the schema
BAITHAK_LOCAL_ORGANIZER_HEADER_ENABLED=true \
  .venv/bin/uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

The app is created by a factory, so `--factory` is required. There is no
module-level `app` object.

### 0.2 Environment variables

All variables use the `BAITHAK_` prefix. `backend/.env.example` documents each
one, with its default.

| Variable | Needed for local use? | Default | Notes |
|---|---|---|---|
| `BAITHAK_DATABASE_URL` | recommended | `sqlite:///./db.sqlite3` | Relative SQLite paths resolve against the working directory. Treated as a secret and never logged with its password. |
| `BAITHAK_LOCAL_ORGANIZER_HEADER_ENABLED` | **yes** (`true`) | `false` | Without it every `/api/v1` call returns 401 `organizer_header_disabled`. Refused at startup when `BAITHAK_ENVIRONMENT=production`. |
| `BAITHAK_ENVIRONMENT` | no | `local` | `local`, `test` or `production`. |
| `BAITHAK_LOG_LEVEL` | no | `INFO` | |
| `BAITHAK_API_V1_PREFIX` | no | `/api/v1` | |
| `BAITHAK_SOLVER_*`, `BAITHAK_MAX_*` | no | see `.env.example` | Solver time and worker limits, concurrent solves per process (2), and event size limits. |

### 0.3 Endpoints

| Method and path | Success | Errors (see each section) |
|---|---|---|
| `GET /health/live` | 200 | — |
| `GET /health/ready` | 200 | 503 when the database is unreachable |
| `POST /api/v1/events/{event_id}/optimization-runs` | 201 | 401, 404, 409, 422, 503, 500 |
| `GET /api/v1/events/{event_id}/plans/{plan_id}` | 200 | 401, 404, 422 |
| `GET /api/v1/events/{event_id}/publication` | 200 | 401, 404 |
| `POST /api/v1/events/{event_id}/publications` | 201 | 401, 404, 409, 422, 500 |

Every `/api/v1` request needs the `X-Baithak-Organizer-Id` header (§1).

### 0.4 Not available in this API version

The frontend must not assume these exist. Each would be a new feature.

- **No endpoints to create, list, read or edit organizers, events, venues,
  tables, guests, households, preferences or constraints.** Event data is
  created through the backend's service layer (`app/services/`), for example
  by a seed script. A client therefore needs an existing `event_id`, the
  organizer ID and the event's current `revision`.
- No endpoint to list or re-read optimization runs. The run, and its plan, are
  returned only by the `POST` that creates it, so keep the plan ID from that
  response.
- No infeasibility diagnosis (BR-SOL-6). An infeasible run returns
  `solver_status: "INFEASIBLE"` with no plans and no explanation.
- **No CORS headers.** A browser app served from another origin (for example
  the Vite dev server on port 5173) must call the API through a same-origin
  proxy, such as Vite's `server.proxy`. The organizer header makes every
  cross-origin request preflighted.
- No authentication. The organizer header is a local development mechanism
  only (§1).

## 1. Conventions

**Organizer context (local development only).** Baithak has no
authentication yet (OQ-8), so event endpoints don't use one. Instead, every
event-scoped request must carry the acting organizer in a header:

```
X-Baithak-Organizer-Id: 3f0c2a8e-5b7d-4e61-9a2c-1d4f8b6e7a90
```

- This is **not authentication**. It is a local development and testing
  mechanism (the decision on OQ-21). It is off unless
  `BAITHAK_LOCAL_ORGANIZER_HEADER_ENABLED=true`.
- The application refuses to start with it enabled when
  `BAITHAK_ENVIRONMENT=production`.
- Authentication is mandatory before any shared deployment (BR-ISO-3).
- Data access stays organizer-scoped. Another organizer's event is answered
  exactly like a missing one (404).

**Optimistic concurrency.** Event mutations, including optimization requests,
carry the event revision the client last saw as `expected_revision` in the JSON
body (BR-REV-2). If it doesn't match, the request is rejected with 409, and the
error's details give the current revision.

**Errors.** Every error uses one envelope:

```json
{ "error": { "code": "not_found", "message": "Event not found.", "details": {} } }
```

`code` is stable and machine-readable. `details` is always an object.
Responses never contain exception text, stack traces, SQL or database URLs;
unexpected failures are a generic `500 internal_error`.

## 2. `POST /api/v1/events/{event_id}/optimization-runs`

Solves the event's **current** inputs and returns the finalized run.
Processing happens in this order:

1. Validate the request.
2. Take a solver slot.
3. Record an immutable input snapshot and a `RUNNING` run.
4. Solve with CP-SAT, with no database transaction held.
5. Validate the plan independently.
6. Store the candidate plan and its metrics, and finalize the run atomically.

The request is synchronous. It returns once the run is finalized, which takes at
most the time limit plus some overhead.

**A successful run creates a candidate plan, not a published plan.** Nothing
is published automatically. Publishing is a separate, explicit organizer action
that has its own revision and staleness checks (D6).

### 2.1 Request

Headers: `Content-Type: application/json` and `X-Baithak-Organizer-Id`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `expected_revision` | integer | yes | The event revision the client saw. |
| `mode` | `"INITIAL"` \| `"REPLAN"` | yes | `REPLAN` needs a published plan as its baseline (D20). |
| `random_seed` | integer | yes | 0 … 2³¹−1. Results are reproducible for a given seed with 1 worker. |
| `objective_weights` | object | no | Integer weights 0 … 1,000,000 for `preferred_zone`, `companion` and `stability`. Omitted keys use the defaults 10 / 10 / 30. Other keys (e.g. warmth) are rejected. |
| `time_limit_seconds` | number | no | Default 10, maximum 30 (provisional, D30). |
| `num_workers` | integer | no | Default 1, maximum 4. |
| `include_invited` | boolean | no | Default `false`: only confirmed guests are seated. |
| `stability_mode` | `"SOFT"` | REPLAN only | Required for `REPLAN`. `FREEZE_UNAFFECTED` and `MAX_MOVES` are not supported yet (422). |
| `max_moves` | integer | no | Only meaningful with `MAX_MOVES`, which isn't supported yet. |
| `requested_alternatives` | integer | no | Must be 1. Alternative plans aren't supported yet (D32). |
| `min_alternative_difference` | integer | no | Must be omitted, for the same reason. |

Unknown fields are rejected. Integers must be JSON integers: `"3"` and `3.0`
are rejected.

```http
POST /api/v1/events/9b6d0c1e-4f2a-4c8b-8e5d-2a7f1c3b9d04/optimization-runs
X-Baithak-Organizer-Id: 3f0c2a8e-5b7d-4e61-9a2c-1d4f8b6e7a90
Content-Type: application/json

{
  "expected_revision": 12,
  "mode": "INITIAL",
  "random_seed": 7,
  "objective_weights": { "companion": 20 }
}
```

### 2.2 Response — `201 Created`

Every run that reaches the solver is stored and returned with **201**, even
when it finds no plan or fails. Check `status`:

| `status` | `solver_status` | `failure_code` | `plans` |
|---|---|---|---|
| `SUCCEEDED` | `OPTIMAL` or `FEASIBLE` | `null` | one candidate plan |
| `SUCCEEDED` | `INFEASIBLE` (no plan satisfies the hard constraints) | `null` | `[]` |
| `SUCCEEDED` | `UNKNOWN` (time limit reached without a plan; not "impossible") | `null` | `[]` |
| `FAILED` | `null` | `MODEL_INVALID`, `VALIDATION_FAILED`, `EVENT_ARCHIVED` or `INTERNAL_ERROR` | `[]` |

Every field comes from stored data:

- `input_snapshot_id` and `input_revision`: the inputs that were solved.
- `baseline_plan_id`: the replanning baseline, or `null`.
- `parameters`: what the solve actually used, including the full effective
  weights.
- `solver_version`: the OR-Tools version.
- `best_objective`, `best_bound` and `wall_time_seconds`, when available.
- `started_at` and `finished_at`, in UTC.
- Each plan's `assignments`, sorted by guest ID.
- Each plan's `metrics`, sorted by key:
  - `objective.preferred_zone`, `objective.companion` and `objective.stability`: the value is the term's contribution, and `details` holds its full breakdown;
  - for replans, also `kept`, `moved`, `forced_moves`, `newly_seated` and `removed`.

  See [`solver-objective.md`](solver-objective.md) §4–§5 for what they mean. The
  `objective.*` values add up to `objective_value`.

**Successful run:**

```json
{
  "id": "c1d2e3f4-0000-4a5b-8c6d-7e8f9a0b1c2d",
  "event_id": "9b6d0c1e-4f2a-4c8b-8e5d-2a7f1c3b9d04",
  "mode": "INITIAL",
  "status": "SUCCEEDED",
  "solver_status": "OPTIMAL",
  "failure_code": null,
  "input_snapshot_id": "5a4b3c2d-1e0f-4a9b-8c7d-6e5f4a3b2c1d",
  "input_revision": 9,
  "baseline_plan_id": null,
  "solver_version": "9.15.6755",
  "parameters": {
    "time_limit_seconds": 10.0,
    "num_workers": 1,
    "random_seed": 7,
    "objective_weights": { "preferred_zone": 10, "companion": 20, "stability": 30 },
    "requested_alternatives": 1,
    "stability_mode": null,
    "max_moves": null,
    "min_alternative_difference": null,
    "include_invited": false
  },
  "best_objective": 30.0,
  "best_bound": 30.0,
  "wall_time_seconds": 0.012,
  "started_at": "2026-12-18T10:15:02.114000Z",
  "finished_at": "2026-12-18T10:15:02.169000Z",
  "plans": [
    {
      "id": "7e6d5c4b-3a29-4180-9f7e-6d5c4b3a2918",
      "version_number": 1,
      "alternative_rank": 1,
      "solver_status": "OPTIMAL",
      "objective_value": 30.0,
      "assignments": [
        { "guest_id": "1b…", "table_id": "a1…" },
        { "guest_id": "2c…", "table_id": "b2…" },
        { "guest_id": "3d…", "table_id": "b2…" }
      ],
      "metrics": [
        {
          "key": "objective.companion",
          "value": 20.0,
          "details": {
            "key": "companion", "direction": "REWARD", "weight": 20, "unit": "guest_pair",
            "evaluated": 1, "satisfied": 1, "unsatisfied": 0, "contribution": 20,
            "item_type": "companion_preference",
            "satisfied_ids": ["9f…"], "unsatisfied_ids": [],
            "details": { "mutual_pairs": 0, "preferences": 1, "preferences_satisfied": 1 }
          }
        },
        { "key": "objective.preferred_zone", "value": 10.0, "details": { "…": "…" } },
        { "key": "objective.stability", "value": 0.0, "details": { "…": "…" } }
      ]
    }
  ]
}
```

**Infeasible run** (abridged: the omitted fields are as above):

```json
{
  "status": "SUCCEEDED",
  "solver_status": "INFEASIBLE",
  "failure_code": null,
  "best_objective": null,
  "best_bound": null,
  "plans": []
}
```

No diagnosis of the conflicting constraints is returned yet (BR-SOL-6 is
outstanding).

**Failed run** (abridged):

```json
{
  "status": "FAILED",
  "solver_status": null,
  "failure_code": "MODEL_INVALID",
  "plans": []
}
```

### 2.3 Error responses

Nothing is written for any of these:

| Status | `code` | When | `details` |
|---|---|---|---|
| 401 | `organizer_required` | The organizer header is missing, is not a UUID, or the local mechanism is disabled. | `reason`: `missing_organizer_header`, `malformed_organizer_header` or `organizer_header_disabled` |
| 404 | `not_found` | No such event for this organizer (also another organizer's event). | `{}` |
| 409 | `conflict` | `expected_revision` is stale. | `{"reason": "revision_mismatch", "current_revision": 13}` |
| 409 | `conflict` | The event is archived. | `{"reason": "archived"}` |
| 422 | `request_validation_error` | Malformed body: wrong types, unknown fields or a missing required field. | `errors`: list of `loc`, `message` and `type` |
| 422 | `domain_validation_error` | A business rule rejects the request. | `reason`: `not_supported` (with `option`), `invalid_objective_weights`, `limit_exceeded` (with `limit`, `maximum`, `actual`), `no_included_guests` or `no_published_plan`; or none for a plain rule message |
| 503 | `solver_busy` | All solver slots of this process are busy. Header `Retry-After: <seconds>`, which is the default time limit rounded up. Retrying is safe. | `{"retry_after_seconds": 10}` |
| 500 | `internal_error` | Unexpected server error. | `{}` |

## 3. The plan object (`PlanOut`)

The plan endpoints in §4 and §5 return every plan in this shape. It contains
the whole stored plan:

| Field | Notes |
|---|---|
| `id`, `event_id` | |
| `source` | `SOLVER` or `MANUAL` |
| `version_number` | Event-wide, increasing. |
| `input_snapshot_id`, `input_revision` | The inputs the plan was computed from. |
| `is_stale` | `true` if the event's inputs changed since (`input_revision` < event input revision). Computed when the plan is read, never stored. |
| `is_current_publication` | `true` if this plan is the event's current publication, at the moment of the read. |
| `optimization_run_id`, `alternative_rank`, `solver_status`, `objective_value` | Set for solver plans; `null` for manual plans. |
| `derived_from_plan_id` | The base plan of a manual plan; `null` for solver plans. |
| `created_at` | UTC. |
| `assignments` | `guest_id`, `table_id` and `explanation` (e.g. `{"placement": "SOLVER"}`), sorted by guest ID. |
| `metrics` | `key`, `value` and `details`, sorted by key. See §2.2 and [`solver-objective.md`](solver-objective.md) §5. |

```json
{
  "id": "7e6d5c4b-3a29-4180-9f7e-6d5c4b3a2918",
  "event_id": "9b6d0c1e-4f2a-4c8b-8e5d-2a7f1c3b9d04",
  "source": "SOLVER",
  "version_number": 1,
  "input_snapshot_id": "5a4b3c2d-1e0f-4a9b-8c7d-6e5f4a3b2c1d",
  "input_revision": 9,
  "is_stale": false,
  "is_current_publication": true,
  "optimization_run_id": "c1d2e3f4-0000-4a5b-8c6d-7e8f9a0b1c2d",
  "alternative_rank": 1,
  "solver_status": "OPTIMAL",
  "objective_value": 30.0,
  "derived_from_plan_id": null,
  "created_at": "2026-12-18T10:15:02.160000Z",
  "assignments": [
    { "guest_id": "1b…", "table_id": "a1…", "explanation": { "placement": "SOLVER" } }
  ],
  "metrics": [
    { "key": "objective.companion", "value": 20.0, "details": { "…": "…" } }
  ]
}
```

## 4. `GET /api/v1/events/{event_id}/plans/{plan_id}`

Returns one stored plan of the event (`200`, a `PlanOut`). It works for
archived events too, since reads are allowed after archiving.

| Status | `code` | When |
|---|---|---|
| 401 | `organizer_required` | Organizer header missing or malformed (§1). |
| 404 | `not_found` | No such event for this organizer (another organizer's event gets the same response), or no such plan in this event (including plans of other events). |
| 422 | `request_validation_error` | A path ID is not a UUID. |

## 5. `GET /api/v1/events/{event_id}/publication`

Returns the event's **current** publication (`200`): the publication with the
highest `sequence_number`, together with its complete plan. The plan's
`is_stale` is computed now. A plan that was fresh when published can be stale
today, and it stays official until another plan is published (BR-PUB-5).
Readable for archived events.

```json
{
  "publication": {
    "id": "0d9e8f7a-6b5c-4d3e-8f1a-2b3c4d5e6f70",
    "plan_id": "7e6d5c4b-3a29-4180-9f7e-6d5c4b3a2918",
    "sequence_number": 2,
    "published_at": "2026-12-18T10:20:41.003000Z",
    "event_revision": 14,
    "event_input_revision": 9,
    "plan_was_stale": false,
    "published_by_organizer_id": "3f0c2a8e-5b7d-4e61-9a2c-1d4f8b6e7a90"
  },
  "plan": { "id": "7e6d5c4b-3a29-4180-9f7e-6d5c4b3a2918", "is_stale": true, "is_current_publication": true, "…": "…" }
}
```

What the publication fields mean:

- `event_revision` and `event_input_revision` are the event's counters at the
  moment of publication.
- `plan_was_stale` records whether the plan was stale *then*.

| Status | `code` | When | `details` |
|---|---|---|---|
| 401 | `organizer_required` | Organizer header missing or malformed. | `reason` |
| 404 | `not_found` | No such event for this organizer. | `{}` |
| 404 | `not_found` | The event has never had a plan published. | `{"reason": "no_published_plan"}` |

## 6. `POST /api/v1/events/{event_id}/publications`

Publishes one stored plan of the event, which makes it the event's official
plan (D6). This is the **only** way a plan becomes published: optimization
runs never publish.

Publishing is an event mutation:

- It requires `expected_revision` and increments the event revision.
- It's atomic: the revision, archived and staleness checks, the revision
  increment and the new publication record happen in one transaction
  (BR-PUB-2, BR-PUB-3).
- Earlier publications are kept as history.
- Publishing the current plan again is allowed and adds another history entry.

**Request**

| Field | Type | Required | Notes |
|---|---|---|---|
| `expected_revision` | integer | yes | The event revision the client saw. |
| `plan_id` | UUID | yes | A stored plan of this event. |
| `acknowledge_stale` | boolean | no | Default `false`. Needed to publish a stale plan; the publication is then recorded with `plan_was_stale: true` (OQ-9). |

Unknown fields are rejected.

```http
POST /api/v1/events/9b6d0c1e-4f2a-4c8b-8e5d-2a7f1c3b9d04/publications
X-Baithak-Organizer-Id: 3f0c2a8e-5b7d-4e61-9a2c-1d4f8b6e7a90
Content-Type: application/json

{ "expected_revision": 13, "plan_id": "7e6d5c4b-3a29-4180-9f7e-6d5c4b3a2918" }
```

**Response — `201 Created`**

The response has the same shape as §5. `publication.event_revision` is the
event's **new** revision (`expected_revision + 1`), which the client must send
with its next event mutation.

```json
{
  "publication": {
    "id": "0d9e8f7a-6b5c-4d3e-8f1a-2b3c4d5e6f70",
    "plan_id": "7e6d5c4b-3a29-4180-9f7e-6d5c4b3a2918",
    "sequence_number": 1,
    "published_at": "2026-12-18T10:20:41.003000Z",
    "event_revision": 14,
    "event_input_revision": 9,
    "plan_was_stale": false,
    "published_by_organizer_id": "3f0c2a8e-5b7d-4e61-9a2c-1d4f8b6e7a90"
  },
  "plan": { "id": "7e6d5c4b-3a29-4180-9f7e-6d5c4b3a2918", "is_current_publication": true, "…": "…" }
}
```

**Errors.** Nothing is written for any of these:

| Status | `code` | When | `details` |
|---|---|---|---|
| 401 | `organizer_required` | Organizer header missing or malformed. | `reason` |
| 404 | `not_found` | No such event for this organizer (another organizer's event gets the same response), or no such plan in this event. | `{}` |
| 409 | `conflict` | `expected_revision` is stale. | `{"reason": "revision_mismatch", "current_revision": 14}` |
| 409 | `conflict` | The event is archived. | `{"reason": "archived"}` |
| 409 | `conflict` | The plan is stale and `acknowledge_stale` is not `true`. | `{"reason": "stale_plan"}` |
| 422 | `request_validation_error` | Malformed body: wrong types, unknown fields or a missing field. | `errors` |
| 500 | `internal_error` | Unexpected server error. The whole publication is rolled back. | `{}` |

## 7. Operational endpoints

Outside the versioned API: the health endpoints (`app/api/routes/health.py`).
They need no organizer header and never return database URLs or error details.

| Endpoint | Response |
|---|---|
| `GET /health/live` | `200 {"status": "ok"}`. The process is up; the database is never touched. |
| `GET /health/ready` | `200 {"status": "ready", "database": "connected"}`, or `503 {"status": "not_ready", "database": "unavailable"}` when the database does not answer `SELECT 1`. |
