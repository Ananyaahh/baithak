"""``POST /api/v1/events/{event_id}/optimization-runs`` end to end (P3.3).

A real application (``create_app``) over a migrated SQLite file, driven with
``TestClient``. Event data is set up through the services. Solver outcomes
that cannot be produced deterministically are injected by replacing the
``solve`` function the executor calls; no test depends on timing.
"""

import dataclasses
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.api.routes import optimization_runs as route_module
from app.api.schemas.optimization_runs import OptimizationRunOut
from app.core.config import Environment, Settings
from app.core.exceptions import SolverBusyError
from app.main import create_app
from app.models import InputSnapshot, OptimizationRun, PlanPublication, SeatingPlan
from app.models.enums import AttendanceStatus
from app.services import event_inputs as inputs
from app.services import run_execution
from app.services.events import archive_event, load_event
from app.services.plans import publish_plan
from app.solver import (
    SOLVER_VERSION,
    SolverAssignment,
    SolverInput,
    SolverMetrics,
    SolverParameters,
    SolverResult,
    evaluate_objective,
    solve,
)
from app.solver import SolverStatus as EngineStatus

CONFIRMED = AttendanceStatus.CONFIRMED
HEADER = "X-Baithak-Organizer-Id"

type Solve = Callable[[SolverInput, SolverParameters], SolverResult]


def api_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "environment": Environment.TEST,
        "database_url": SecretStr("sqlite://"),  # unused: the engine is injected
        "local_organizer_header_enabled": True,
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
def api_app(db_engine: Engine) -> FastAPI:
    return create_app(api_settings(solver_max_concurrent_solves=1), engine=db_engine)


@pytest.fixture
def client(api_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(api_app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def event(world: Any) -> dict[str, Any]:
    world.apply(inputs.create_venue, name="Hall")
    garden = world.apply(inputs.create_zone, name="Garden")
    t1 = world.apply(inputs.create_table, label="T1", capacity=2, zone_id=garden.id)
    t2 = world.apply(inputs.create_table, label="T2", capacity=2)
    a = world.apply(inputs.create_guest, full_name="A", attendance_status=CONFIRMED)
    b = world.apply(inputs.create_guest, full_name="B", attendance_status=CONFIRMED)
    c = world.apply(inputs.create_guest, full_name="C", attendance_status=CONFIRMED)
    world.apply(inputs.add_preferred_zone, a.id, garden.id)
    world.apply(inputs.add_companion, b.id, c.id)
    return {"t1": t1, "t2": t2, "a": a, "b": b, "c": c}


@pytest.fixture
def post(client: TestClient, world: Any) -> Callable[..., Any]:
    def send(
        *,
        organizer: str | None = "default",
        event_id: uuid.UUID | None = None,
        headers: dict[str, str] | None = None,
        **body: Any,
    ) -> Any:
        payload: dict[str, Any] = {
            "expected_revision": world.revision,
            "mode": "INITIAL",
            "random_seed": 7,
        }
        payload.update(body)
        sent = dict(headers or {})
        if organizer == "default":
            sent[HEADER] = str(world.ref.organizer_id)
        elif organizer is not None:
            sent[HEADER] = organizer
        target = event_id or world.ref.event_id
        return client.post(f"/api/v1/events/{target}/optimization-runs", json=payload, headers=sent)

    return send


@pytest.fixture
def patch_solve(monkeypatch: pytest.MonkeyPatch) -> Callable[[Solve], None]:
    def install(replacement: Solve) -> None:
        monkeypatch.setattr(run_execution, "solve", replacement)

    return install


def count(db: Session, model: type[Any]) -> int:
    db.commit()  # end any read transaction: see the API's writes
    return db.execute(sa.select(sa.func.count()).select_from(model)).scalar_one()


def assert_error(response: Any, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"} and body["error"]["code"] == code
    details: dict[str, Any] = body["error"]["details"]
    return details


def assert_nothing_written(db: Session) -> None:
    assert count(db, OptimizationRun) == 0 and count(db, InputSnapshot) == 0


def with_status(status: EngineStatus) -> Solve:
    def fake(problem: SolverInput, parameters: SolverParameters) -> SolverResult:
        return dataclasses.replace(solve(problem, parameters), status=status)

    return fake


def no_solution(status: EngineStatus) -> Solve:
    def fake(problem: SolverInput, parameters: SolverParameters) -> SolverResult:
        return SolverResult(status, SolverMetrics(wall_time_seconds=0.5))

    return fake


# --- successful runs ----------------------------------------------------------------------


def test_optimal_run_returns_the_finalized_run_and_its_candidate_plan(
    db: Session, world: Any, event: dict[str, Any], post: Callable[..., Any]
) -> None:
    response = post(objective_weights={"companion": 3})

    assert response.status_code == 201, response.text
    body = response.json()
    OptimizationRunOut.model_validate(body)  # the declared response contract
    assert body["event_id"] == str(world.ref.event_id)
    assert (body["mode"], body["status"], body["solver_status"]) == (
        "INITIAL",
        "SUCCEEDED",
        "OPTIMAL",
    )
    assert body["failure_code"] is None and body["baseline_plan_id"] is None
    assert body["solver_version"] == SOLVER_VERSION
    assert body["input_revision"] == load_event(db, world.ref).input_revision
    assert body["parameters"] == {
        "time_limit_seconds": 10.0,
        "num_workers": 1,
        "random_seed": 7,
        "objective_weights": {"preferred_zone": 10, "companion": 3, "stability": 30},
        "requested_alternatives": 1,
        "stability_mode": None,
        "max_moves": None,
        "min_alternative_difference": None,
        "include_invited": False,
    }
    assert body["started_at"] and body["finished_at"]
    [plan] = body["plans"]
    assert (plan["version_number"], plan["alternative_rank"], plan["solver_status"]) == (
        1,
        1,
        "OPTIMAL",
    )
    assert plan["objective_value"] == body["best_objective"] == 13.0
    seating = {a["guest_id"]: a["table_id"] for a in plan["assignments"]}
    assert seating[str(event["a"].id)] == str(event["t1"].id)
    assert seating[str(event["b"].id)] == seating[str(event["c"].id)]
    metrics = {m["key"]: m for m in plan["metrics"]}
    assert set(metrics) == {
        "objective.companion",
        "objective.preferred_zone",
        "objective.stability",
    }
    assert sum(m["value"] for m in metrics.values()) == plan["objective_value"]
    assert metrics["objective.companion"]["details"]["weight"] == 3
    assert metrics["objective.companion"]["details"]["satisfied"] == 1


def test_feasible_run_is_a_success_with_a_plan(
    event: dict[str, Any], post: Callable[..., Any], patch_solve: Callable[[Solve], None]
) -> None:
    patch_solve(with_status(EngineStatus.FEASIBLE))

    body = post().json()

    assert (body["status"], body["solver_status"]) == ("SUCCEEDED", "FEASIBLE")
    assert [p["solver_status"] for p in body["plans"]] == ["FEASIBLE"]


def test_replan_reports_its_baseline(
    db: Session, world: Any, event: dict[str, Any], post: Callable[..., Any]
) -> None:
    first = post().json()
    world.apply(publish_plan, uuid.UUID(first["plans"][0]["id"]))

    body = post(mode="REPLAN", stability_mode="SOFT").json()

    assert body["baseline_plan_id"] == first["plans"][0]["id"]
    keys = {m["key"] for m in body["plans"][0]["metrics"]}
    assert {"kept", "moved", "forced_moves", "newly_seated", "removed"} <= keys


# --- runs without a plan ------------------------------------------------------------------


def test_infeasible_run_has_no_candidate_plan(
    world: Any, event: dict[str, Any], post: Callable[..., Any]
) -> None:
    a, b, c = event["a"], event["b"], event["c"]
    for x, y in ((a, b), (b, c), (a, c)):
        world.apply(inputs.add_keep_apart, x.id, y.id)

    response = post()

    assert response.status_code == 201
    body = response.json()
    OptimizationRunOut.model_validate(body)
    assert (body["status"], body["solver_status"], body["plans"]) == (
        "SUCCEEDED",
        "INFEASIBLE",
        [],
    )
    assert body["best_objective"] is None and body["failure_code"] is None


def test_unknown_run_has_no_candidate_plan(
    event: dict[str, Any], post: Callable[..., Any], patch_solve: Callable[[Solve], None]
) -> None:
    patch_solve(no_solution(EngineStatus.UNKNOWN))

    body = post().json()

    assert (body["status"], body["solver_status"], body["plans"]) == ("SUCCEEDED", "UNKNOWN", [])
    assert body["wall_time_seconds"] == 0.5


# --- failed runs ----------------------------------------------------------------------------


def test_model_invalid_is_a_failed_run(
    db: Session,
    event: dict[str, Any],
    post: Callable[..., Any],
    patch_solve: Callable[[Solve], None],
) -> None:
    patch_solve(no_solution(EngineStatus.MODEL_INVALID))

    response = post()

    assert response.status_code == 201
    body = response.json()
    OptimizationRunOut.model_validate(body)
    assert (body["status"], body["solver_status"], body["failure_code"]) == (
        "FAILED",
        None,
        "MODEL_INVALID",
    )
    assert body["plans"] == [] and count(db, SeatingPlan) == 0


def test_invalid_plan_is_a_failed_run(
    db: Session,
    event: dict[str, Any],
    post: Callable[..., Any],
    patch_solve: Callable[[Solve], None],
) -> None:
    def overfull(problem: SolverInput, parameters: SolverParameters) -> SolverResult:
        seats = tuple(SolverAssignment(g.id, problem.tables[0].id) for g in problem.guests)
        return SolverResult(
            EngineStatus.OPTIMAL,
            SolverMetrics(wall_time_seconds=0.1),
            assignments=seats,
            objective_value=0.0,
            best_bound=0.0,
            objective=evaluate_objective(problem, seats),
        )

    patch_solve(overfull)

    body = post().json()

    assert (body["status"], body["failure_code"], body["plans"]) == (
        "FAILED",
        "VALIDATION_FAILED",
        [],
    )
    assert count(db, SeatingPlan) == 0


def test_solver_exception_is_a_failed_run_without_internals(
    event: dict[str, Any], post: Callable[..., Any], patch_solve: Callable[[Solve], None]
) -> None:
    def explode(problem: SolverInput, parameters: SolverParameters) -> SolverResult:
        raise RuntimeError("secret internals")

    patch_solve(explode)

    response = post()

    assert response.status_code == 201
    assert response.json()["failure_code"] == "INTERNAL_ERROR"
    assert "secret" not in response.text


def test_unexpected_error_is_a_generic_500(
    db: Session,
    event: dict[str, Any],
    post: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("sqlite:///secret.db password=hunter2")

    monkeypatch.setattr(route_module, "execute_run", broken)

    response = post()

    details = assert_error(response, 500, "internal_error")
    assert details == {}
    assert "secret" not in response.text and "hunter2" not in response.text
    assert "Traceback" not in response.text


# --- request and business-rule rejections -------------------------------------------------


@pytest.mark.parametrize(
    ("body", "option"),
    [
        ({"requested_alternatives": 2}, "requested_alternatives"),
        ({"min_alternative_difference": 1}, "requested_alternatives"),
    ],
)
def test_unsupported_options_are_rejected_before_creating_a_run(
    db: Session,
    event: dict[str, Any],
    post: Callable[..., Any],
    body: dict[str, Any],
    option: str,
) -> None:
    details = assert_error(post(**body), 422, "domain_validation_error")

    assert details == {"reason": "not_supported", "option": option}
    assert_nothing_written(db)


def test_unsupported_stability_mode_is_rejected_before_creating_a_run(
    db: Session, world: Any, event: dict[str, Any], post: Callable[..., Any]
) -> None:
    first = post().json()
    world.apply(publish_plan, uuid.UUID(first["plans"][0]["id"]))
    runs = count(db, OptimizationRun)

    response = post(mode="REPLAN", stability_mode="FREEZE_UNAFFECTED")

    assert assert_error(response, 422, "domain_validation_error")["reason"] == "not_supported"
    assert count(db, OptimizationRun) == runs


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ({"objective_weights": {"warmth": 2}}, "invalid_objective_weights"),
        ({"time_limit_seconds": 31}, "limit_exceeded"),
        ({"num_workers": 9}, "limit_exceeded"),
    ],
)
def test_business_rule_violations_are_422(
    db: Session,
    event: dict[str, Any],
    post: Callable[..., Any],
    body: dict[str, Any],
    reason: str,
) -> None:
    details = assert_error(post(**body), 422, "domain_validation_error")

    assert details["reason"] == reason
    assert_nothing_written(db)


@pytest.mark.parametrize(
    "body",
    [
        {"expected_revision": "3"},
        {"random_seed": 1.5},
        {"mode": "SIDEWAYS"},
        {"solver_version": "9.9"},  # not a client field
        {"unexpected": True},
    ],
)
def test_malformed_requests_are_422(
    db: Session, event: dict[str, Any], post: Callable[..., Any], body: dict[str, Any]
) -> None:
    details = assert_error(post(**body), 422, "request_validation_error")

    assert details["errors"]
    assert_nothing_written(db)


def test_empty_event_is_422(db: Session, post: Callable[..., Any]) -> None:
    details = assert_error(post(), 422, "domain_validation_error")

    assert details["reason"] == "no_included_guests"


# --- event access, revision and archive ---------------------------------------------------


def test_missing_event_is_404(db: Session, event: dict[str, Any], post: Callable[..., Any]) -> None:
    assert_error(post(event_id=uuid.uuid4()), 404, "not_found")
    assert_nothing_written(db)


def test_another_organizers_event_is_404_like_a_missing_one(
    db: Session,
    session_factory: Any,
    event: dict[str, Any],
    post: Callable[..., Any],
    new_world: Callable[..., Any],
) -> None:
    with session_factory() as other_session:
        stranger = new_world(other_session)

    foreign = post(organizer=str(stranger.ref.organizer_id))
    missing = post(event_id=uuid.uuid4())

    assert_error(foreign, 404, "not_found")
    assert foreign.json() == missing.json()  # no hint that the event exists
    assert_nothing_written(db)


def test_stale_revision_is_409_with_the_current_revision(
    db: Session, world: Any, event: dict[str, Any], post: Callable[..., Any]
) -> None:
    details = assert_error(post(expected_revision=world.revision - 1), 409, "conflict")

    assert details == {"reason": "revision_mismatch", "current_revision": world.revision}
    assert_nothing_written(db)


def test_archived_event_is_409(
    db: Session, world: Any, event: dict[str, Any], post: Callable[..., Any]
) -> None:
    world.apply(archive_event)

    details = assert_error(post(), 409, "conflict")

    assert details == {"reason": "archived"}
    assert_nothing_written(db)


# --- organizer header (local development only) --------------------------------------------


def test_missing_organizer_header_is_401(
    db: Session, event: dict[str, Any], post: Callable[..., Any]
) -> None:
    details = assert_error(post(organizer=None), 401, "organizer_required")

    assert details == {"reason": "missing_organizer_header"}
    assert_nothing_written(db)


@pytest.mark.parametrize("value", ["not-a-uuid", "12345", " "])
def test_malformed_organizer_header_is_401(
    db: Session, event: dict[str, Any], post: Callable[..., Any], value: str
) -> None:
    details = assert_error(post(organizer=value), 401, "organizer_required")

    assert details["reason"] in {"malformed_organizer_header", "missing_organizer_header"}
    assert value.strip() == "" or details["reason"] == "malformed_organizer_header"
    assert "not-a-uuid" not in str(details)  # the value is never echoed
    assert_nothing_written(db)


def test_organizer_header_is_checked_before_the_body(
    event: dict[str, Any], post: Callable[..., Any]
) -> None:
    assert_error(post(organizer=None, mode="SIDEWAYS"), 401, "organizer_required")


def test_organizer_can_run_their_own_event(event: dict[str, Any], post: Callable[..., Any]) -> None:
    assert post().status_code == 201


def test_disabled_header_mechanism_identifies_nobody(
    db: Session, db_engine: Engine, world: Any, event: dict[str, Any]
) -> None:
    app = create_app(api_settings(local_organizer_header_enabled=False), engine=db_engine)
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(
            f"/api/v1/events/{world.ref.event_id}/optimization-runs",
            json={"expected_revision": world.revision, "mode": "INITIAL", "random_seed": 1},
            headers={HEADER: str(world.ref.organizer_id)},
        )

    assert assert_error(response, 401, "organizer_required") == {
        "reason": "organizer_header_disabled"
    }
    assert_nothing_written(db)


def test_production_rejects_the_local_organizer_header() -> None:
    with pytest.raises(ValidationError, match="must not be enabled in the production"):
        api_settings(environment=Environment.PRODUCTION)

    # Settings built without validation are stopped at startup as well.
    values = {**dict(api_settings()), "environment": Environment.PRODUCTION}
    unchecked = Settings.model_construct(**values)
    with pytest.raises(RuntimeError, match="must not be enabled in the production"):
        create_app(unchecked)


def test_production_starts_with_the_local_organizer_header_disabled(engine: Engine) -> None:
    settings = api_settings(
        environment=Environment.PRODUCTION, local_organizer_header_enabled=False
    )

    app = create_app(settings, engine=engine)

    assert app.state.settings.local_organizer_header_enabled is False


# --- publication ----------------------------------------------------------------------------


def test_a_successful_run_publishes_nothing(
    db: Session, event: dict[str, Any], post: Callable[..., Any]
) -> None:
    post()
    post()

    assert count(db, PlanPublication) == 0
    assert count(db, SeatingPlan) == 2


# --- shared solve slots -------------------------------------------------------------------


def test_saturated_slots_return_503_with_retry_after(
    db: Session, api_app: FastAPI, event: dict[str, Any], post: Callable[..., Any]
) -> None:
    with api_app.state.solve_slots.slot():
        response = post()

    details = assert_error(response, 503, "solver_busy")
    assert response.headers["Retry-After"] == "10"
    assert details == {"retry_after_seconds": 10}
    assert_nothing_written(db)


def test_retry_after_rounds_the_default_time_limit_up(
    db_engine: Engine, world: Any, event: dict[str, Any]
) -> None:
    app = create_app(
        api_settings(solver_max_concurrent_solves=1, solver_default_time_limit_seconds=2.5),
        engine=db_engine,
    )
    with TestClient(app, raise_server_exceptions=False) as client, app.state.solve_slots.slot():
        response = client.post(
            f"/api/v1/events/{world.ref.event_id}/optimization-runs",
            json={"expected_revision": world.revision, "mode": "INITIAL", "random_seed": 1},
            headers={HEADER: str(world.ref.organizer_id)},
        )

    assert response.status_code == 503 and response.headers["Retry-After"] == "3"


def test_requests_share_the_applications_solve_slots(
    api_app: FastAPI,
    event: dict[str, Any],
    post: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    patch_solve: Callable[[Solve], None],
) -> None:
    seen: list[object] = []
    real_execute = run_execution.execute_run

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["slots"])
        return real_execute(*args, **kwargs)

    def busy_meanwhile(problem: SolverInput, parameters: SolverParameters) -> SolverResult:
        # The app's only slot is held by this request while it solves.
        with pytest.raises(SolverBusyError), api_app.state.solve_slots.slot():
            pass  # pragma: no cover - the slot is taken
        return solve(problem, parameters)

    monkeypatch.setattr(route_module, "execute_run", spy)
    patch_solve(busy_meanwhile)

    responses = [post(), post(), post()]

    assert [r.status_code for r in responses] == [201, 201, 201]  # released each time
    assert len(seen) == 3 and all(s is api_app.state.solve_slots for s in seen)
    with api_app.state.solve_slots.slot():
        pass  # free again afterwards


def test_a_failed_run_releases_its_slot(
    api_app: FastAPI,
    event: dict[str, Any],
    post: Callable[..., Any],
    patch_solve: Callable[[Solve], None],
) -> None:
    patch_solve(no_solution(EngineStatus.MODEL_INVALID))
    assert post().json()["status"] == "FAILED"

    with api_app.state.solve_slots.slot():
        pass
