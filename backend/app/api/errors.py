"""Translation of exceptions into one consistent JSON error envelope.

Every error response produced by the API has this shape::

    {
      "error": {
        "code": "not_found",            # stable, machine-readable identifier
        "message": "Event 42 not found",  # human-readable summary
        "details": {}                    # structured extra data, always an object
      }
    }

Error codes:

=============================  ======  ==========================================
code                           status  raised by
=============================  ======  ==========================================
``organizer_required``         401     ``OrganizerContextError``
``not_found``                  404     ``NotFoundError`` or an unknown route
``conflict``                   409     ``ConflictError``
``domain_validation_error``    422     ``DomainValidationError``
``solver_busy``                503     ``SolverBusyError`` (with ``Retry-After``)
``request_validation_error``   422     FastAPI request parsing/validation
``method_not_allowed``         405     unsupported HTTP method on a route
``http_error``                 varies  any other ``HTTPException``
``internal_error``             500     any unexpected exception
=============================  ======  ==========================================

Internal errors never expose exception messages or tracebacks to clients.
Only *unmapped* application errors become ``internal_error``; a deliberately
mapped server-side status (503 ``solver_busy``) is reported as itself.
"""

import logging
from collections.abc import Mapping
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import (
    BaithakError,
    ConflictError,
    DomainValidationError,
    NotFoundError,
    OrganizerContextError,
    SolverBusyError,
)

logger = logging.getLogger(__name__)

INTERNAL_ERROR_MESSAGE = "An unexpected error occurred."

_STATUS_BY_ERROR: dict[type[BaithakError], int] = {
    OrganizerContextError: HTTPStatus.UNAUTHORIZED,
    NotFoundError: HTTPStatus.NOT_FOUND,
    ConflictError: HTTPStatus.CONFLICT,
    DomainValidationError: HTTPStatus.UNPROCESSABLE_ENTITY,
    SolverBusyError: HTTPStatus.SERVICE_UNAVAILABLE,
}

_CODE_BY_HTTP_STATUS: dict[int, str] = {
    HTTPStatus.NOT_FOUND: "not_found",
    HTTPStatus.METHOD_NOT_ALLOWED: "method_not_allowed",
}


class ErrorBody(BaseModel):
    code: str = Field(description="Stable, machine-readable error identifier.")
    message: str = Field(description="Human-readable summary of the error.")
    details: dict[str, Any] = Field(
        default_factory=dict, description="Structured, error-specific information."
    )


class ErrorResponse(BaseModel):
    """Envelope returned for every error response."""

    error: ErrorBody


# Attached to the versioned router so the OpenAPI document describes the real
# error shape. Resource-specific statuses (404, 409) are declared per route.
ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    HTTPStatus.UNPROCESSABLE_ENTITY: {
        "model": ErrorResponse,
        "description": "Request or business-rule validation failed.",
    },
    HTTPStatus.INTERNAL_SERVER_ERROR: {
        "model": ErrorResponse,
        "description": "Unexpected server error.",
    },
}


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(error=ErrorBody(code=code, message=message, details=details or {}))
    return JSONResponse(
        status_code=status_code,
        content=jsonable_encoder(body),
        headers=headers,
    )


def _status_for(exc: BaithakError) -> int | None:
    """The mapped status, or None for an unmapped (internal) error."""
    for error_type in type(exc).__mro__:
        if error_type in _STATUS_BY_ERROR:
            return _STATUS_BY_ERROR[error_type]
    return None


async def handle_baithak_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, BaithakError)
    status_code = _status_for(exc)
    if status_code is None:
        logger.error(
            "Unmapped application error on %s %s",
            request.method,
            request.url.path,
            exc_info=exc,
        )
        return error_response(
            HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error", INTERNAL_ERROR_MESSAGE
        )
    headers = None
    if isinstance(exc, SolverBusyError):
        headers = {"Retry-After": str(exc.retry_after_seconds)}
    return error_response(status_code, exc.code, exc.message, exc.details, headers=headers)


async def handle_request_validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    # Only loc/message/type are returned: the raw "input" may contain sensitive
    # values and "ctx" may contain objects that are not JSON-serialisable.
    errors = [
        {
            "loc": list(err.get("loc", ())),
            "message": err.get("msg", ""),
            "type": err.get("type", ""),
        }
        for err in exc.errors()
    ]
    return error_response(
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "request_validation_error",
        "Request validation failed.",
        {"errors": jsonable_encoder(errors)},
    )


async def handle_http_exception(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code = _CODE_BY_HTTP_STATUS.get(exc.status_code, "http_error")
    details: dict[str, Any]
    if isinstance(exc.detail, str):
        message, details = exc.detail, {}
    else:
        message = HTTPStatus(exc.status_code).phrase
        details = {"detail": jsonable_encoder(exc.detail)}
    return error_response(exc.status_code, code, message, details, headers=exc.headers)


async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "Unhandled exception on %s %s",
        request.method,
        request.url.path,
        exc_info=exc,
    )
    return error_response(
        HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error", INTERNAL_ERROR_MESSAGE
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(BaithakError, handle_baithak_error)
    app.add_exception_handler(RequestValidationError, handle_request_validation_error)
    app.add_exception_handler(StarletteHTTPException, handle_http_exception)
    app.add_exception_handler(Exception, handle_unexpected_error)
