"""Snapshot -> SolverInput translation, lock-reference filtering, and the single validator."""

import copy
import random
from typing import Any

import pytest

from app.services.plan_validation import validate_plan
from app.services.solver_adapter import solver_input_from_snapshot
from app.solver import (
    ObjectiveWeights,
    SolverAssignment,
    SolverCompanionPreference,
    SolverGuest,
    SolverInputError,
    SolverRelationship,
    SolverTable,
    SolverTableLock,
    SolverZonePreference,
    verify_assignments,
)


def table(table_id: str, capacity: int, **flags: Any) -> dict[str, Any]:
    return {
        "id": table_id,
        "zone_id": None,
        "capacity": capacity,
        "is_accessible": flags.get("accessible", False),
        "warmth_level": 0,
        "is_active": flags.get("active", True),
    }


def snapshot(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "format_version": 1,
        "include_invited": False,
        "is_winter_event": False,
        "zone_ids": [],
        "tables": [table("t1", 3), table("t2", 3, accessible=True), table("t3", 2, active=False)],
        "guests": [
            {"id": "a", "requires_accessible_seating": False},
            {"id": "b", "requires_accessible_seating": True},
            {"id": "c", "requires_accessible_seating": False},
        ],
        "excluded_guest_ids": ["x"],
        "required_households": [{"id": "h", "member_ids": ["a", "c"]}],
        "keep_apart": [{"id": "k", "guest_ids": ["a", "b"]}],
        "pins": [{"id": "p", "guest_id": "b", "table_id": "t2"}],
        "locks": [{"id": "L", "table_id": "t1"}],
        "preferred_zones": [],
        "companions": [],
        "warmth": [],
    }
    base.update(overrides)
    return base


def test_snapshot_maps_onto_solver_input() -> None:
    problem = solver_input_from_snapshot(snapshot())

    assert problem.guests == (
        SolverGuest("a"),
        SolverGuest("b", requires_accessible_seating=True),
        SolverGuest("c"),
    )
    assert problem.tables[2] == SolverTable("t3", 2, is_active=False, is_accessible=False)
    assert problem.households[0].member_ids == ("a", "c")
    assert problem.keep_apart == (SolverRelationship("k", ("a", "b")),)
    assert problem.pins[0].table_id == "t2"
    assert problem.excluded_guest_ids == frozenset({"x"})
    assert problem.locks == ()  # no lock reference: locks have no effect (initial run)


def test_lock_reference_keeps_only_still_included_guests() -> None:
    reference = {"a": "t1", "c": "t1", "x": "t1", "b": "t2"}  # x is now excluded

    problem = solver_input_from_snapshot(snapshot(), lock_reference=reference)

    assert problem.locks == (SolverTableLock("L", "t1", ("a", "c")),)


def test_lock_reference_without_guests_at_the_table_gives_an_empty_lock() -> None:
    problem = solver_input_from_snapshot(snapshot(), lock_reference={"b": "t2"})

    assert problem.locks == (SolverTableLock("L", "t1", ()),)


def test_lock_reference_naming_an_unknown_guest_is_rejected() -> None:
    with pytest.raises(SolverInputError, match="malformed"):
        solver_input_from_snapshot(snapshot(), lock_reference={"ghost": "t1"})


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: s.pop("locks"),
        lambda s: s.update(surprise=1),
        lambda s: s.update(format_version=2),
        lambda s: s.update(excluded_guest_ids="x"),
        lambda s: s.update(tables="t1"),
        lambda s: s["tables"][0].pop("warmth_level"),
        lambda s: s["guests"][0].update(name="Asha"),
        lambda s: s["keep_apart"][0].update(guest_ids="ab"),
        lambda s: s["keep_apart"][0].update(guest_ids=["a", "b", "c"]),
        lambda s: s["required_households"][0].update(member_ids="ac"),
        lambda s: s["pins"][0].update(guest_id="x"),  # pin of an excluded guest
        lambda s: s["tables"][0].update(capacity="3"),
    ],
)
def test_malformed_snapshots_are_rejected_not_repaired(mutate: Any) -> None:
    content = snapshot()
    mutate(content)

    with pytest.raises(SolverInputError):
        solver_input_from_snapshot(content)


def test_non_mapping_snapshot_is_rejected() -> None:
    with pytest.raises(SolverInputError):
        solver_input_from_snapshot([])  # type: ignore[arg-type]


# --- one validator ------------------------------------------------------------------------


def test_service_validator_is_the_solver_verifier() -> None:
    rng = random.Random(7)
    content = snapshot()
    reference = {"a": "t1", "c": "t1", "b": "t2"}
    problem = solver_input_from_snapshot(content, lock_reference=reference)
    tables = ["t1", "t2", "t3", "t9"]
    guests = ["a", "b", "c", "x", "zz"]
    for _ in range(500):
        mapping = {g: rng.choice(tables) for g in rng.sample(guests, rng.randint(0, 5))}

        via_service = validate_plan(content, mapping, lock_reference=reference)
        direct = verify_assignments(problem, [SolverAssignment(g, t) for g, t in mapping.items()])

        assert tuple(via_service) == direct


def test_violations_do_not_depend_on_input_order() -> None:
    content = snapshot()
    reversed_content = copy.deepcopy(content)
    for key in ("tables", "guests", "required_households", "keep_apart", "pins", "locks"):
        reversed_content[key].reverse()
    mapping = {"a": "t3", "b": "t1", "c": "t1", "x": "t2", "zz": "t9"}
    reversed_mapping = dict(reversed(list(mapping.items())))
    reference = {"a": "t1", "c": "t1"}

    first = validate_plan(content, mapping, lock_reference=reference)
    second = validate_plan(reversed_content, reversed_mapping, lock_reference=reference)

    assert first == second
    assert [v.rule for v in first] == [
        "EXCLUDED_GUEST_SEATED",
        "UNKNOWN_GUEST",
        "INACTIVE_TABLE",
        "HOUSEHOLD_SPLIT",
        "ACCESSIBILITY",
        "PIN",
        "LOCK",
    ]
    assert first[0].as_dict() == {
        "rule": "EXCLUDED_GUEST_SEATED",
        "guest_ids": ["x"],
        "table_ids": ["t2"],
    }


# --- soft preferences, baseline and weights (P3.1) ---------------------------------------


def soft_snapshot() -> dict[str, Any]:
    return snapshot(
        zone_ids=["G"],
        tables=[{**table("t1", 3), "zone_id": "G"}, table("t2", 3, accessible=True)],
        preferred_zones=[{"id": "zp", "guest_id": "a", "zone_id": "G"}],
        companions=[
            {"id": "c1", "guest_id": "a", "companion_guest_id": "c"},
            {"id": "c2", "guest_id": "c", "companion_guest_id": "a"},
        ],
        warmth=[],
    )


def test_soft_preferences_map_onto_the_objective() -> None:
    problem = solver_input_from_snapshot(soft_snapshot())

    assert [t.zone_id for t in problem.tables] == ["G", None]
    assert problem.zone_preferences == (SolverZonePreference("zp", "a", "G"),)
    assert problem.companion_preferences == (
        SolverCompanionPreference("c1", "a", "c"),
        SolverCompanionPreference("c2", "c", "a"),
    )
    assert problem.baseline == ()
    assert problem.weights == ObjectiveWeights()


def test_baseline_keeps_only_still_included_guests_and_weights_pass_through() -> None:
    weights = ObjectiveWeights(preferred_zone=1, companion=2, stability=3)

    problem = solver_input_from_snapshot(
        soft_snapshot(), baseline={"c": "t1", "x": "t2", "a": "t1"}, weights=weights
    )

    assert problem.baseline == (SolverAssignment("a", "t1"), SolverAssignment("c", "t1"))
    assert problem.weights is weights


def test_baseline_naming_an_unknown_guest_is_rejected() -> None:
    with pytest.raises(SolverInputError) as excinfo:
        solver_input_from_snapshot(soft_snapshot(), baseline={"ghost": "t1"})

    assert excinfo.value.problems == ["baseline names unknown guests: ['ghost']"]


def test_baseline_naming_an_unknown_table_is_rejected() -> None:
    with pytest.raises(SolverInputError):
        solver_input_from_snapshot(soft_snapshot(), baseline={"a": "t9"})
