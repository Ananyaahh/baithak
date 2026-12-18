"""The plan validator entry point (BR-HC-1 to BR-HC-7), via the snapshot adapter."""

from typing import Any

import pytest

from app.services.plan_validation import (
    ACCESSIBILITY,
    CAPACITY_EXCEEDED,
    HOUSEHOLD_SPLIT,
    INACTIVE_TABLE,
    KEEP_APART,
    LOCK,
    PIN,
    UNKNOWN_GUEST,
    UNKNOWN_TABLE,
    UNSEATED_GUEST,
    validate_plan,
)


def table(table_id: str, capacity: int, *, active: bool, accessible: bool) -> dict[str, Any]:
    return {
        "id": table_id,
        "zone_id": None,
        "capacity": capacity,
        "is_accessible": accessible,
        "warmth_level": 0,
        "is_active": active,
    }


def snapshot(**overrides: Any) -> dict[str, Any]:
    """A complete format-v1 snapshot (the adapter rejects partial ones)."""
    base: dict[str, Any] = {
        "format_version": 1,
        "include_invited": False,
        "is_winter_event": False,
        "zone_ids": [],
        "guests": [
            {"id": "a", "requires_accessible_seating": False},
            {"id": "b", "requires_accessible_seating": False},
            {"id": "c", "requires_accessible_seating": True},
        ],
        "excluded_guest_ids": ["gone"],
        "tables": [
            table("t1", 2, active=True, accessible=False),
            table("t2", 2, active=True, accessible=True),
            table("t3", 4, active=False, accessible=True),
        ],
        "required_households": [],
        "keep_apart": [],
        "pins": [],
        "locks": [],
        "preferred_zones": [],
        "companions": [],
        "warmth": [],
    }
    base.update(overrides)
    return base


VALID = {"a": "t1", "b": "t1", "c": "t2"}


def rules(violations: list[Any]) -> list[str]:
    return [v.rule for v in violations]


def test_valid_plan_has_no_violations() -> None:
    assert validate_plan(snapshot(), VALID) == []


@pytest.mark.parametrize(
    ("assignments", "expected"),
    [
        ({"a": "t1", "c": "t2"}, [UNSEATED_GUEST]),
        ({**VALID, "zz": "t2"}, [UNKNOWN_GUEST]),
        ({**VALID, "c": "t9"}, [UNKNOWN_TABLE]),
        ({**VALID, "c": "t3"}, [INACTIVE_TABLE]),
        ({"a": "t2", "b": "t2", "c": "t2"}, [CAPACITY_EXCEEDED]),
        ({**VALID, "c": "t1"}, [CAPACITY_EXCEEDED, ACCESSIBILITY]),
    ],
)
def test_seating_rules(assignments: dict[str, str], expected: list[str]) -> None:
    assert rules(validate_plan(snapshot(), assignments)) == expected


def test_required_household_must_share_a_table() -> None:
    data = snapshot(required_households=[{"id": "h", "member_ids": ["a", "b"]}])

    violations = validate_plan(data, {"a": "t1", "b": "t2", "c": "t2"})

    assert rules(violations) == [HOUSEHOLD_SPLIT]
    assert violations[0].table_ids == ("t1", "t2")


def test_keep_apart() -> None:
    data = snapshot(keep_apart=[{"id": "k", "guest_ids": ["a", "b"]}])

    assert rules(validate_plan(data, VALID)) == [KEEP_APART]
    assert validate_plan(data, {"a": "t1", "b": "t2", "c": "t2"}) == []


def test_pin() -> None:
    data = snapshot(pins=[{"id": "p", "guest_id": "a", "table_id": "t2"}])

    assert rules(validate_plan(data, VALID)) == [PIN]


def test_lock_is_relative_to_the_reference_and_ignores_excluded_guests() -> None:
    data = snapshot(locks=[{"id": "l", "table_id": "t1"}])
    reference = {"a": "t1", "b": "t1", "gone": "t1", "c": "t2"}  # "gone" is no longer included

    assert validate_plan(data, VALID, lock_reference=reference) == []
    violations = validate_plan(data, {"a": "t1", "b": "t2", "c": "t2"}, lock_reference=reference)
    assert rules(violations) == [LOCK]
    assert violations[0].guest_ids == ("b",)


def test_lock_has_no_effect_without_a_reference() -> None:
    data = snapshot(locks=[{"id": "l", "table_id": "t1"}])

    assert validate_plan(data, {"a": "t2", "b": "t1", "c": "t2"}) == []


def test_violation_serialises_for_error_details() -> None:
    [violation] = validate_plan(snapshot(), {"a": "t1", "c": "t2"})

    assert violation.as_dict() == {"rule": UNSEATED_GUEST, "guest_ids": ["b"], "table_ids": []}
