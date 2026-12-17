import pytest

from app.core.exceptions import (
    BaithakError,
    ConflictError,
    DomainValidationError,
    NotFoundError,
)


@pytest.mark.parametrize(
    ("error_type", "code"),
    [
        (BaithakError, "internal_error"),
        (NotFoundError, "not_found"),
        (ConflictError, "conflict"),
        (DomainValidationError, "domain_validation_error"),
    ],
)
def test_error_codes(error_type: type[BaithakError], code: str) -> None:
    error = error_type("something happened")

    assert isinstance(error, BaithakError)
    assert error.code == code
    assert error.message == "something happened"
    assert str(error) == "something happened"
    assert error.details == {}


def test_details_are_copied() -> None:
    source = {"event_id": 7}
    error = NotFoundError("Event 7 not found", details=source)
    source["event_id"] = 8

    assert error.details == {"event_id": 7}
