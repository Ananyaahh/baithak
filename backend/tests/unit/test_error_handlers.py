"""The API returns the documented error envelope for every failure mode."""

import logging
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api.errors import ERROR_RESPONSES, INTERNAL_ERROR_MESSAGE, ErrorResponse
from app.core.config import Settings
from app.core.exceptions import (
    BaithakError,
    ConflictError,
    DomainValidationError,
    NotFoundError,
    SolverBusyError,
)
from app.main import create_app

SECRET = "db-password-123"


def _probe_router() -> APIRouter:
    """Test-only routes that raise each kind of failure."""
    router = APIRouter(prefix="/probe", responses=ERROR_RESPONSES)

    @router.get("/not-found")
    def not_found() -> None:
        raise NotFoundError("Event 42 not found", details={"event_id": 42})

    @router.get("/conflict")
    def conflict() -> None:
        raise ConflictError("Table label already used", details={"label": "T1"})

    @router.get("/domain-invalid")
    def domain_invalid() -> None:
        raise DomainValidationError("Capacity must cover pinned guests")

    @router.get("/unmapped")
    def unmapped() -> None:
        raise BaithakError(f"leaks {SECRET}")

    @router.get("/crash")
    def crash() -> None:
        raise RuntimeError(f"leaks {SECRET}")

    @router.get("/teapot")
    def teapot() -> None:
        raise HTTPException(status_code=418, detail="I'm a teapot")

    @router.get("/structured-http")
    def structured_http() -> None:
        raise HTTPException(status_code=400, detail={"field": "x"})

    @router.get("/busy")
    def busy() -> None:
        raise SolverBusyError(retry_after_seconds=10)

    @router.get("/typed")
    def typed(n: int) -> dict[str, int]:
        return {"n": n}

    return router


@pytest.fixture
def probe_app(settings: Settings) -> FastAPI:
    app = create_app(settings)
    app.include_router(_probe_router(), prefix=settings.api_v1_prefix)
    return app


@pytest.fixture
def probe_client(probe_app: FastAPI) -> Iterator[TestClient]:
    # raise_server_exceptions=False: assert on the 500 response a real client receives.
    with TestClient(probe_app, raise_server_exceptions=False) as client:
        yield client


def _error(response: Any) -> dict[str, Any]:
    body = response.json()
    ErrorResponse.model_validate(body)  # shape matches the documented model
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details"}
    error: dict[str, Any] = body["error"]
    return error


@pytest.mark.parametrize(
    ("path", "status", "code", "message", "details"),
    [
        ("not-found", 404, "not_found", "Event 42 not found", {"event_id": 42}),
        ("conflict", 409, "conflict", "Table label already used", {"label": "T1"}),
        (
            "domain-invalid",
            422,
            "domain_validation_error",
            "Capacity must cover pinned guests",
            {},
        ),
        ("teapot", 418, "http_error", "I'm a teapot", {}),
        ("structured-http", 400, "http_error", "Bad Request", {"detail": {"field": "x"}}),
    ],
)
def test_mapped_errors(
    probe_client: TestClient,
    path: str,
    status: int,
    code: str,
    message: str,
    details: dict[str, Any],
) -> None:
    response = probe_client.get(f"/api/v1/probe/{path}")

    assert response.status_code == status
    assert response.headers["content-type"] == "application/json"
    assert _error(response) == {"code": code, "message": message, "details": details}


@pytest.mark.parametrize("path", ["unmapped", "crash"])
def test_internal_errors_do_not_leak(
    probe_client: TestClient, path: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR, logger="app.api.errors"):
        response = probe_client.get(f"/api/v1/probe/{path}")

    assert response.status_code == 500
    assert _error(response) == {
        "code": "internal_error",
        "message": INTERNAL_ERROR_MESSAGE,
        "details": {},
    }
    assert SECRET not in response.text
    # The full error is still logged server-side for diagnosis.
    assert any(SECRET in str(record.exc_info[1]) for record in caplog.records if record.exc_info)


def test_request_validation_error(probe_client: TestClient) -> None:
    response = probe_client.get("/api/v1/probe/typed", params={"n": "not-a-number"})

    assert response.status_code == 422
    error = _error(response)
    assert error["code"] == "request_validation_error"
    assert error["message"] == "Request validation failed."
    [item] = error["details"]["errors"]
    assert item["loc"] == ["query", "n"]
    assert item["type"] == "int_parsing"
    assert set(item) == {"loc", "message", "type"}  # raw input is never echoed
    assert "not-a-number" not in response.text


def test_missing_parameter_is_validation_error(probe_client: TestClient) -> None:
    response = probe_client.get("/api/v1/probe/typed")

    assert response.status_code == 422
    assert _error(response)["details"]["errors"][0]["type"] == "missing"


def test_unknown_route(probe_client: TestClient) -> None:
    response = probe_client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    assert _error(response) == {"code": "not_found", "message": "Not Found", "details": {}}


def test_method_not_allowed_keeps_allow_header(probe_client: TestClient) -> None:
    response = probe_client.post("/api/v1/probe/typed")

    assert response.status_code == 405
    assert _error(response)["code"] == "method_not_allowed"
    assert response.headers["allow"] == "GET"


def test_openapi_documents_error_envelope(probe_client: TestClient) -> None:
    schema = probe_client.get("/openapi.json").json()

    assert "ErrorResponse" in schema["components"]["schemas"]
    responses = schema["paths"]["/api/v1/probe/typed"]["get"]["responses"]
    for status in ("422", "500"):
        ref = responses[status]["content"]["application/json"]["schema"]["$ref"]
        assert ref == "#/components/schemas/ErrorResponse"
    assert "HTTPValidationError" not in schema["components"]["schemas"]


def test_solver_busy_is_a_retryable_503(probe_client: TestClient) -> None:
    response = probe_client.get("/api/v1/probe/busy")

    assert response.status_code == 503
    assert response.headers["retry-after"] == "10"
    assert _error(response) == {
        "code": "solver_busy",
        "message": "The optimizer is busy. Please try again shortly.",
        "details": {"retry_after_seconds": 10},
    }
