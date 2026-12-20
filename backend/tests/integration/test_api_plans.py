"""Plan retrieval and publication endpoints end to end (P3.4).

A real application over a migrated SQLite file. Plans are produced by the real
optimization endpoint (CP-SAT on a 3-guest event, deterministic); event data
is set up through the services.
"""

import uuid
from collections.abc import Callable, Iterator
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session

from app.api.schemas.plans import PlanOut, PublicationOut
from app.core.config import Environment, Settings
from app.main import create_app
from app.models import Assignment, PlanMetric, PlanPublication
from app.models.enums import AttendanceStatus
from app.services import event_inputs as inputs
from app.services import plans as plan_service
from app.services.events import EventRef, archive_event, create_event, load_event

CONFIRMED = AttendanceStatus.CONFIRMED
HEADER = "X-Baithak-Organizer-Id"


@pytest.fixture
def api_app(db_engine: Engine) -> FastAPI:
    settings = Settings(
        _env_file=None,
        environment=Environment.TEST,
        database_url=SecretStr("sqlite://"),  # unused: the engine is injected
        local_organizer_header_enabled=True,
    )
    return create_app(settings, engine=db_engine)


@pytest.fixture
def client(api_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(api_app, raise_server_exceptions=False) as test_client:
        yield test_client


def populate(session: Session, ref: EventRef, guests: int = 3) -> None:
    """A hall with two 4-seat tables and ``guests`` confirmed guests."""
    revision = load_event(session, ref).revision
    session.commit()
    revision = inputs.create_venue(session, ref, revision, name="Hall").revision
    for label in ("T1", "T2"):
        revision = inputs.create_table(session, ref, revision, label=label, capacity=4).revision
    for i in range(guests):
        revision = inputs.create_guest(
            session, ref, revision, full_name=f"Guest {i}", attendance_status=CONFIRMED
        ).revision


class Api:
    """HTTP helpers bound to one event and its organizer."""

    def __init__(self, client: TestClient, session: Session, ref: EventRef) -> None:
        self.client, self.session, self.ref = client, session, ref

    def revision(self) -> int:
        value = load_event(self.session, self.ref).revision
        self.session.commit()
        return value

    def headers(self, organizer: uuid.UUID | None = None) -> dict[str, str]:
        return {HEADER: str(organizer or self.ref.organizer_id)}

    def optimize(self) -> dict[str, Any]:
        response = self.client.post(
            f"/api/v1/events/{self.ref.event_id}/optimization-runs",
            json={"expected_revision": self.revision(), "mode": "INITIAL", "random_seed": 7},
            headers=self.headers(),
        )
        assert response.status_code == 201, response.text
        plan: dict[str, Any] = response.json()["plans"][0]
        return plan

    def get_plan(
        self, plan_id: Any, *, event_id: Any = None, organizer: uuid.UUID | None = None
    ) -> Any:
        return self.client.get(
            f"/api/v1/events/{event_id or self.ref.event_id}/plans/{plan_id}",
            headers=self.headers(organizer),
        )

    def get_publication(self, *, event_id: Any = None, organizer: uuid.UUID | None = None) -> Any:
        return self.client.get(
            f"/api/v1/events/{event_id or self.ref.event_id}/publication",
            headers=self.headers(organizer),
        )

    def publish(
        self,
        plan_id: Any,
        *,
        expected_revision: int | None = None,
        event_id: Any = None,
        organizer: uuid.UUID | None = None,
        **extra: Any,
    ) -> Any:
        body = {
            "expected_revision": self.revision()
            if expected_revision is None
            else expected_revision,
            "plan_id": str(plan_id),
            **extra,
        }
        return self.client.post(
            f"/api/v1/events/{event_id or self.ref.event_id}/publications",
            json=body,
            headers=self.headers(organizer),
        )

    def change_inputs(self) -> None:
        """An optimization-input change: makes earlier plans stale."""
        inputs.create_guest(
            self.session, self.ref, self.revision(), full_name="Late", attendance_status=CONFIRMED
        )


@pytest.fixture
def api(client: TestClient, world: Any) -> Api:
    populate(world.session, world.ref)
    return Api(client, world.session, world.ref)


@pytest.fixture
def stranger(client: TestClient, session_factory: Any, new_world: Callable[..., Any]) -> Api:
    """Another organizer's event with a plan."""
    other_session = session_factory()
    other = new_world(other_session)
    populate(other_session, other.ref)
    return Api(client, other_session, other.ref)


@pytest.fixture
def sibling(client: TestClient, world: Any) -> Api:
    """A second event of the same organizer."""
    second = create_event(world.session, world.ref.organizer_id, name="Second")
    ref = EventRef(world.ref.organizer_id, second.id)
    populate(world.session, ref)
    return Api(client, world.session, ref)


def count(session: Session, model: type[Any]) -> int:
    session.commit()
    return session.execute(sa.select(sa.func.count()).select_from(model)).scalar_one()


def assert_error(response: Any, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"} and body["error"]["code"] == code
    details: dict[str, Any] = body["error"]["details"]
    return details


# --- GET /events/{event_id}/plans/{plan_id} -----------------------------------------------


def test_plan_is_returned_complete(api: Api) -> None:
    created = api.optimize()

    response = api.get_plan(created["id"])

    assert response.status_code == 200, response.text
    body = response.json()
    PlanOut.model_validate(body)
    assert body["id"] == created["id"] and body["event_id"] == str(api.ref.event_id)
    assert (body["source"], body["version_number"], body["alternative_rank"]) == ("SOLVER", 1, 1)
    assert body["solver_status"] == "OPTIMAL" and body["objective_value"] == 0.0
    assert body["optimization_run_id"] and body["derived_from_plan_id"] is None
    assert body["input_revision"] == load_event(api.session, api.ref).input_revision
    assert body["is_stale"] is False and body["is_current_publication"] is False
    assert body["created_at"]
    stored = api.session.execute(
        sa.select(Assignment).where(Assignment.plan_id == uuid.UUID(created["id"]))
    ).scalars()
    expected: list[dict[str, Any]] = [
        {"guest_id": str(a.guest_id), "table_id": str(a.table_id), "explanation": a.explanation}
        for a in stored
    ]
    expected.sort(key=lambda a: str(a["guest_id"]))
    assert body["assignments"] == expected and len(expected) == 3
    assert {a["explanation"]["placement"] for a in body["assignments"]} == {"SOLVER"}
    keys = [m["key"] for m in body["metrics"]]
    assert (
        keys
        == sorted(keys)
        == [
            "objective.companion",
            "objective.preferred_zone",
            "objective.stability",
        ]
    )
    assert body["metrics"] == created["metrics"]
    assert all(m["details"]["key"] == m["key"].split(".")[1] for m in body["metrics"])


def test_plan_reads_take_a_fixed_number_of_queries(api: Api, db_engine: Engine) -> None:
    small = api.optimize()
    for i in range(5):
        inputs.create_guest(
            api.session, api.ref, api.revision(), full_name=f"More {i}", attendance_status=CONFIRMED
        )
    large = api.optimize()
    statements: list[str] = []

    def record(*args: Any) -> None:
        statements.append(args[2])

    event.listen(db_engine, "before_cursor_execute", record)
    try:
        api.get_plan(small["id"])
        small_count = len(statements)
        statements.clear()
        api.get_plan(large["id"])
        large_count = len(statements)
    finally:
        event.remove(db_engine, "before_cursor_execute", record)

    assert len(large["assignments"]) == 8 and len(small["assignments"]) == 3
    assert small_count == large_count <= 8  # no N+1 over assignments or metrics


def test_missing_plan_is_404(api: Api) -> None:
    api.optimize()

    assert_error(api.get_plan(uuid.uuid4()), 404, "not_found")


def test_plan_of_another_event_is_404(api: Api, sibling: Api) -> None:
    foreign = sibling.optimize()

    assert_error(api.get_plan(foreign["id"]), 404, "not_found")
    assert sibling.get_plan(foreign["id"]).status_code == 200


def test_another_organizers_event_is_indistinguishable_from_a_missing_one(
    api: Api, stranger: Api
) -> None:
    theirs = stranger.optimize()

    foreign = api.get_plan(theirs["id"], event_id=stranger.ref.event_id)
    missing = api.get_plan(theirs["id"], event_id=uuid.uuid4())

    assert_error(foreign, 404, "not_found")
    assert foreign.json() == missing.json()


def test_archived_event_remains_readable(api: Api, world: Any) -> None:
    created = api.optimize()
    world.refresh()
    world.apply(archive_event)

    response = api.get_plan(created["id"])

    assert response.status_code == 200 and response.json()["id"] == created["id"]


def test_staleness_follows_the_event_input_revision(api: Api) -> None:
    created = api.optimize()
    fresh = api.get_plan(created["id"]).json()
    assert fresh["is_stale"] is False

    api.change_inputs()

    stale = api.get_plan(created["id"]).json()
    assert stale["is_stale"] is True
    assert stale["input_revision"] == fresh["input_revision"]  # the plan itself is unchanged
    assert stale["input_revision"] < load_event(api.session, api.ref).input_revision


def test_current_publication_flag(api: Api) -> None:
    first, second = api.optimize(), api.optimize()
    assert api.get_plan(first["id"]).json()["is_current_publication"] is False

    api.publish(first["id"])
    assert api.get_plan(first["id"]).json()["is_current_publication"] is True
    assert api.get_plan(second["id"]).json()["is_current_publication"] is False

    api.publish(second["id"])
    assert api.get_plan(first["id"]).json()["is_current_publication"] is False
    assert api.get_plan(second["id"]).json()["is_current_publication"] is True


# --- GET /events/{event_id}/publication ---------------------------------------------------


def test_current_publication_is_the_latest_by_sequence(api: Api) -> None:
    first, second = api.optimize(), api.optimize()
    api.publish(first["id"])
    api.publish(second["id"])

    response = api.get_publication()

    assert response.status_code == 200, response.text
    body = response.json()
    PublicationOut.model_validate(body)
    assert body["publication"]["sequence_number"] == 2
    assert body["publication"]["plan_id"] == second["id"]
    assert body["plan"] == api.get_plan(second["id"]).json()  # the complete plan
    assert len(body["plan"]["assignments"]) == 3 and len(body["plan"]["metrics"]) == 3


def test_no_publication_is_404_no_published_plan(api: Api) -> None:
    api.optimize()

    details = assert_error(api.get_publication(), 404, "not_found")

    assert details == {"reason": "no_published_plan"}


def test_publication_of_another_organizers_event_is_404_event(api: Api, stranger: Api) -> None:
    stranger.publish(stranger.optimize()["id"])

    foreign = api.get_publication(event_id=stranger.ref.event_id)
    missing = api.get_publication(event_id=uuid.uuid4())

    assert_error(foreign, 404, "not_found")
    assert foreign.json() == missing.json()
    assert "reason" not in foreign.json()["error"]["details"]


def test_current_publication_reports_current_staleness(api: Api) -> None:
    api.publish(api.optimize()["id"])
    api.change_inputs()

    body = api.get_publication().json()

    assert body["publication"]["plan_was_stale"] is False  # fresh when published
    assert body["plan"]["is_stale"] is True  # stale now (BR-PUB-5: still official)
    assert body["plan"]["is_current_publication"] is True


def test_current_publication_of_an_archived_event_is_readable(api: Api, world: Any) -> None:
    api.publish(api.optimize()["id"])
    world.refresh()
    world.apply(archive_event)

    assert api.get_publication().status_code == 200


# --- POST /events/{event_id}/publications -------------------------------------------------


def test_fresh_plan_is_published(api: Api) -> None:
    created = api.optimize()
    before = api.revision()

    response = api.publish(created["id"], expected_revision=before)

    assert response.status_code == 201, response.text
    body = response.json()
    PublicationOut.model_validate(body)
    publication = body["publication"]
    assert publication["event_revision"] == before + 1 == api.revision()
    event_now = load_event(api.session, api.ref)
    assert publication["event_input_revision"] == event_now.input_revision
    assert publication["sequence_number"] == 1 and publication["plan_was_stale"] is False
    assert publication["published_by_organizer_id"] == str(api.ref.organizer_id)
    assert publication["plan_id"] == created["id"] and publication["published_at"]
    assert body["plan"]["id"] == created["id"]
    assert body["plan"]["is_current_publication"] is True and body["plan"]["is_stale"] is False
    assert len(body["plan"]["assignments"]) == 3 and len(body["plan"]["metrics"]) == 3
    assert api.get_publication().json() == body


def test_stale_plan_without_acknowledgement_is_409(api: Api) -> None:
    created = api.optimize()
    api.change_inputs()
    before = api.revision()

    details = assert_error(api.publish(created["id"]), 409, "conflict")

    assert details == {"reason": "stale_plan"}
    assert count(api.session, PlanPublication) == 0 and api.revision() == before


def test_stale_plan_with_acknowledgement_is_published_and_recorded_stale(api: Api) -> None:
    created = api.optimize()
    api.change_inputs()

    response = api.publish(created["id"], acknowledge_stale=True)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["publication"]["plan_was_stale"] is True
    assert body["plan"]["is_stale"] is True and body["plan"]["is_current_publication"] is True


def test_acknowledging_a_fresh_plan_records_it_fresh(api: Api) -> None:
    body = api.publish(api.optimize()["id"], acknowledge_stale=True).json()

    assert body["publication"]["plan_was_stale"] is False


def test_revision_mismatch_is_409(api: Api) -> None:
    created = api.optimize()
    current = api.revision()

    details = assert_error(
        api.publish(created["id"], expected_revision=current - 1), 409, "conflict"
    )

    assert details == {"reason": "revision_mismatch", "current_revision": current}
    assert count(api.session, PlanPublication) == 0


def test_archived_event_is_409(api: Api, world: Any) -> None:
    created = api.optimize()
    world.refresh()
    world.apply(archive_event)

    details = assert_error(api.publish(created["id"]), 409, "conflict")

    assert details == {"reason": "archived"}
    assert count(api.session, PlanPublication) == 0


def test_missing_or_foreign_plans_are_404(api: Api, sibling: Api, stranger: Api) -> None:
    api.optimize()
    other_event_plan = sibling.optimize()["id"]
    other_organizer_plan = stranger.optimize()["id"]

    assert_error(api.publish(uuid.uuid4()), 404, "not_found")
    assert_error(api.publish(other_event_plan), 404, "not_found")
    assert_error(api.publish(other_organizer_plan), 404, "not_found")
    foreign_event = api.publish(
        other_organizer_plan, event_id=stranger.ref.event_id, expected_revision=stranger.revision()
    )
    missing_event = api.publish(other_organizer_plan, event_id=uuid.uuid4())
    assert_error(foreign_event, 404, "not_found")
    assert foreign_event.json() == missing_event.json()
    assert count(api.session, PlanPublication) == 0


def test_republishing_the_current_plan_is_allowed(api: Api) -> None:
    created = api.optimize()
    first = api.publish(created["id"]).json()["publication"]

    second = api.publish(created["id"]).json()["publication"]

    assert second["sequence_number"] == 2 and second["plan_id"] == created["id"]
    assert second["event_revision"] == first["event_revision"] + 1


def test_publication_history_is_append_only(api: Api) -> None:
    first_plan, second_plan = api.optimize(), api.optimize()
    first = api.publish(first_plan["id"]).json()["publication"]
    api.publish(second_plan["id"])

    rows = (
        api.session.execute(sa.select(PlanPublication).order_by(PlanPublication.sequence_number))
        .scalars()
        .all()
    )

    assert [r.sequence_number for r in rows] == [1, 2]
    assert str(rows[0].id) == first["id"] and str(rows[0].plan_id) == first_plan["id"]
    assert rows[0].event_revision == first["event_revision"]
    assert rows[0].plan_was_stale is False


def test_failed_publication_writes_nothing(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    created = api.optimize()
    before = api.revision()
    real = plan_service.current_publication
    calls = {"n": 0}

    def fail_after_the_revision_update(*args: Any, **kwargs: Any) -> Any:
        # Called by publish_plan after its UPDATE of the event, before the insert.
        calls["n"] += 1
        raise RuntimeError("disk full")

    monkeypatch.setattr(plan_service, "current_publication", fail_after_the_revision_update)

    response = api.publish(created["id"], expected_revision=before)

    monkeypatch.setattr(plan_service, "current_publication", real)
    assert calls["n"] == 1
    assert_error(response, 500, "internal_error")
    assert "disk full" not in response.text
    assert api.revision() == before  # the revision increment was rolled back with it
    assert count(api.session, PlanPublication) == 0


def test_publishing_is_explicit_only(api: Api) -> None:
    api.optimize()
    api.optimize()

    assert count(api.session, PlanPublication) == 0
    assert count(api.session, PlanMetric) == 6


# --- request validation and organizer context ---------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {"plan_id": "not-a-uuid"},
        {"acknowledge_stale": "yes"},
        {"expected_revision": "7"},
        {"unexpected": True},
    ],
)
def test_malformed_publication_requests_are_422(api: Api, body: dict[str, Any]) -> None:
    created = api.optimize()
    payload = {"expected_revision": api.revision(), "plan_id": created["id"], **body}

    response = api.client.post(
        f"/api/v1/events/{api.ref.event_id}/publications", json=payload, headers=api.headers()
    )

    assert_error(response, 422, "request_validation_error")
    assert count(api.session, PlanPublication) == 0


def test_missing_plan_id_is_422(api: Api) -> None:
    response = api.client.post(
        f"/api/v1/events/{api.ref.event_id}/publications",
        json={"expected_revision": api.revision()},
        headers=api.headers(),
    )

    assert_error(response, 422, "request_validation_error")


def test_malformed_path_uuid_is_422(api: Api) -> None:
    assert_error(api.get_plan("not-a-uuid"), 422, "request_validation_error")


@pytest.mark.parametrize("method", ["get_plan", "get_publication", "publish"])
def test_every_endpoint_requires_the_organizer_header(api: Api, method: str) -> None:
    calls = {
        "get_plan": lambda: api.client.get(
            f"/api/v1/events/{api.ref.event_id}/plans/{uuid.uuid4()}"
        ),
        "get_publication": lambda: api.client.get(f"/api/v1/events/{api.ref.event_id}/publication"),
        "publish": lambda: api.client.post(
            f"/api/v1/events/{api.ref.event_id}/publications",
            json={"expected_revision": 1, "plan_id": str(uuid.uuid4())},
        ),
    }

    details = assert_error(calls[method](), 401, "organizer_required")

    assert details == {"reason": "missing_organizer_header"}
