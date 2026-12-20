"""Application exception hierarchy.

These exceptions describe *what* went wrong in domain terms. They know nothing
about HTTP; the API layer (``app.api.errors``) maps them to status codes.

Expected outcomes, such as an infeasible seating problem, are results and are
never modelled as exceptions.
"""

from collections.abc import Mapping
from typing import Any, ClassVar


class BaithakError(Exception):
    """Base class for all errors raised deliberately by Baithak code."""

    code: ClassVar[str] = "internal_error"

    def __init__(self, message: str, *, details: Mapping[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details: dict[str, Any] = dict(details or {})


class NotFoundError(BaithakError):
    """A requested resource does not exist (or is not visible to the caller)."""

    code = "not_found"


class ConflictError(BaithakError):
    """The request conflicts with the current state of a resource."""

    code = "conflict"


class DomainValidationError(BaithakError):
    """Input is well-formed but violates a business rule."""

    code = "domain_validation_error"


class OrganizerContextError(BaithakError):
    """The request does not identify the acting organizer.

    Raised before any data is read. Not an authentication failure: Baithak has
    no authentication yet (OQ-8); in local development the organizer comes
    from a request header (OQ-21).
    """

    code = "organizer_required"


class SolverInternalError(BaithakError):
    """The optimization engine was misused or produced an invalid result.

    This is a defect in Baithak (malformed solver input, an invalid CP-SAT
    model, or a solution that fails independent verification), never an
    expected outcome such as an infeasible seating problem (BR-SOL-5). The API
    reports it as a generic internal error.
    """

    code = "solver_internal_error"


class SolverBusyError(BaithakError):
    """Every solver slot of this process is in use (BR-LIM-3, D30).

    Retryable: the API answers 503 with a ``Retry-After`` header. Raised
    before anything is written, so retrying is always safe.
    """

    code = "solver_busy"

    def __init__(self, *, retry_after_seconds: int) -> None:
        super().__init__(
            "The optimizer is busy. Please try again shortly.",
            details={"retry_after_seconds": retry_after_seconds},
        )
        self.retry_after_seconds = retry_after_seconds
