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
