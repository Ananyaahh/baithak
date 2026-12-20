"""The soft objective (P3.1): formulation, breakdown and solver behaviour.

Every case is small enough to check by hand. Assertions on seating are made
only where the optimum is unique.
"""

import random
from typing import Any

import pytest

from app.solver import (
    ObjectiveDirection,
    ObjectiveTermKey,
    ObjectiveWeights,
    SolverAssignment,
    SolverCompanionPreference,
    SolverGuest,
    SolverHousehold,
    SolverInput,
    SolverInputError,
    SolverParameters,
    SolverPin,
    SolverRelationship,
    SolverResult,
    SolverStatus,
    SolverTable,
    SolverTableLock,
    SolverZonePreference,
    evaluate_objective,
    solve,
    verify_assignments,
)
from app.solver.objective import ObjectiveVerificationError, check_objective_value

PARAMS = SolverParameters(time_limit_seconds=10.0, num_workers=1, random_seed=11)
ZONE, COMPANION, STABILITY = (
    ObjectiveTermKey.PREFERRED_ZONE,
    ObjectiveTermKey.COMPANION,
    ObjectiveTermKey.STABILITY,
)


def guests(*ids: str, accessible: str = "") -> tuple[SolverGuest, ...]:
    return tuple(SolverGuest(g, requires_accessible_seating=g in accessible) for g in ids)


def seats(mapping: dict[str, str]) -> tuple[SolverAssignment, ...]:
    return tuple(SolverAssignment(g, t) for g, t in mapping.items())


def zone_pref(guest: str, zone: str) -> SolverZonePreference:
    return SolverZonePreference(f"z-{guest}", guest, zone)


def wish(guest: str, companion: str) -> SolverCompanionPreference:
    return SolverCompanionPreference(f"c-{guest}-{companion}", guest, companion)


def solved(problem: SolverInput) -> SolverResult:
    """Solve and check the properties every solution must have."""
    result = solve(problem, PARAMS)
    assert result.has_solution
    assert verify_assignments(problem, result.assignments) == ()  # hard constraints hold
    assert result.objective is not None
    assert result.objective == evaluate_objective(problem, result.assignments)
    assert result.objective_value == result.objective.total
    if result.status is SolverStatus.OPTIMAL:
        assert result.best_bound == result.objective_value
    return result


# A garden table in zone G and two hall tables in zone H.
TABLES = (
    SolverTable("g1", 2, zone_id="G"),
    SolverTable("h1", 2, zone_id="H"),
    SolverTable("h2", 2, zone_id="H"),
)


# --- the evaluator on known arrangements -------------------------------------------------


def test_breakdown_of_a_known_arrangement() -> None:
    problem = SolverInput(
        guests=guests(*"abcd"),
        tables=TABLES,
        zone_preferences=(zone_pref("a", "G"), zone_pref("b", "G"), zone_pref("c", "Z")),
        companion_preferences=(wish("a", "b"), wish("c", "d")),
        baseline=seats({"a": "g1", "b": "h1", "c": "h1"}),
        weights=ObjectiveWeights(preferred_zone=3, companion=5, stability=7),
    )

    breakdown = evaluate_objective(problem, seats({"a": "g1", "b": "g1", "c": "h1", "d": "h2"}))

    zone = breakdown.term(ZONE)
    assert (zone.evaluated, zone.satisfied, zone.contribution) == (3, 2, 6)
    assert zone.satisfied_ids == ("z-a", "z-b") and zone.unsatisfied_ids == ("z-c",)
    companion = breakdown.term(COMPANION)
    assert (companion.evaluated, companion.satisfied, companion.contribution) == (2, 1, 5)
    assert companion.satisfied_ids == ("c-a-b",) and companion.unsatisfied_ids == ("c-c-d",)
    stability = breakdown.term(STABILITY)
    assert stability.direction is ObjectiveDirection.PENALTY
    assert (stability.evaluated, stability.satisfied, stability.contribution) == (3, 2, -7)
    assert stability.unsatisfied_ids == ("b",)  # b moved from h1 to g1
    assert dict(stability.details) == {
        "baseline_guests": 3,
        "newly_seated": 1,
        "rule_forced_moves": 0,
    }
    assert breakdown.total == 6 + 5 - 7


def test_breakdown_serialises_deterministically() -> None:
    problem = SolverInput(
        guests=guests("a"), tables=TABLES, zone_preferences=(zone_pref("a", "G"),)
    )

    data: dict[str, Any] = evaluate_objective(problem, seats({"a": "g1"})).as_dict()

    assert data["total"] == 10
    assert [term["key"] for term in data["terms"]] == ["preferred_zone", "companion", "stability"]
    assert data["terms"][0] == {
        "key": "preferred_zone",
        "direction": "REWARD",
        "weight": 10,
        "unit": "preference",
        "evaluated": 1,
        "satisfied": 1,
        "unsatisfied": 0,
        "contribution": 10,
        "item_type": "zone_preference",
        "satisfied_ids": ["z-a"],
        "unsatisfied_ids": [],
        "details": {},
    }


def test_mutual_wish_is_one_pair_not_two() -> None:
    problem = SolverInput(
        guests=guests("a", "b"),
        tables=TABLES,
        companion_preferences=(wish("a", "b"), wish("b", "a")),
    )

    together = evaluate_objective(problem, seats({"a": "h1", "b": "h1"})).term(COMPANION)
    apart = evaluate_objective(problem, seats({"a": "h1", "b": "h2"})).term(COMPANION)

    assert (together.evaluated, together.satisfied, together.contribution) == (1, 1, 10)
    assert dict(together.details) == {
        "mutual_pairs": 1,
        "preferences": 2,
        "preferences_satisfied": 2,
    }
    assert together.satisfied_ids == ("c-a-b", "c-b-a")
    assert (apart.satisfied, apart.contribution) == (0, 0)
    assert apart.unsatisfied_ids == ("c-a-b", "c-b-a")


def test_one_directional_wish_counts_like_a_mutual_one() -> None:
    one_way = SolverInput(
        guests=guests("a", "b"), tables=TABLES, companion_preferences=(wish("a", "b"),)
    )

    term = evaluate_objective(one_way, seats({"a": "h1", "b": "h1"})).term(COMPANION)

    assert (term.satisfied, term.contribution) == (1, 10)


def test_companion_counts_are_pairs_and_ids_are_preference_records() -> None:
    # {a, b}: mutual wish, seated together. {c, d}: one-way wish, seated apart.
    problem = SolverInput(
        guests=guests(*"abcd"),
        tables=TABLES,
        companion_preferences=(wish("a", "b"), wish("b", "a"), wish("c", "d")),
    )

    term = evaluate_objective(problem, seats({"a": "h1", "b": "h1", "c": "h2", "d": "g1"})).term(
        COMPANION
    )

    assert (term.unit, term.item_type) == ("guest_pair", "companion_preference")
    assert (term.evaluated, term.satisfied, term.unsatisfied) == (2, 1, 1)  # pairs
    assert term.contribution == 10  # one reward for the satisfied pair
    assert term.satisfied_ids == ("c-a-b", "c-b-a") and term.unsatisfied_ids == ("c-c-d",)
    details = dict(term.details)
    assert details == {"mutual_pairs": 1, "preferences": 3, "preferences_satisfied": 2}
    assert details["preferences_satisfied"] == len(term.satisfied_ids)
    assert details["preferences"] == len(term.satisfied_ids) + len(term.unsatisfied_ids)


def test_rule_forced_moves_and_new_guests_are_not_penalised() -> None:
    problem = SolverInput(
        guests=guests(*"abcde", accessible="b"),
        tables=(
            SolverTable("off", 4, is_active=False),
            SolverTable("plain", 4),
            SolverTable("ramp", 4, is_accessible=True),
            SolverTable("lk", 4),
        ),
        pins=(SolverPin("p", "c", "ramp"),),
        locks=(SolverTableLock("L", "lk", ()),),
        # a: table now inactive; b: now needs access; c: pinned elsewhere;
        # d: locked table keeps nobody; e is newly seated.
        baseline=seats({"a": "off", "b": "plain", "c": "plain", "d": "lk"}),
    )

    term = evaluate_objective(
        problem, seats({"a": "plain", "b": "ramp", "c": "ramp", "d": "plain", "e": "plain"})
    ).term(STABILITY)

    assert (term.evaluated, term.contribution) == (0, 0)
    assert dict(term.details) == {"baseline_guests": 4, "newly_seated": 1, "rule_forced_moves": 4}


def test_tables_without_a_zone_never_satisfy_a_zone_preference() -> None:
    problem = SolverInput(
        guests=guests("a"),
        tables=(SolverTable("t", 2),),
        zone_preferences=(zone_pref("a", "G"),),
    )

    assert evaluate_objective(problem, seats({"a": "t"})).total == 0


def test_zero_weight_terms_are_evaluated_but_contribute_nothing() -> None:
    problem = SolverInput(
        guests=guests("a", "b"),
        tables=TABLES,
        zone_preferences=(zone_pref("a", "G"),),
        companion_preferences=(wish("a", "b"),),
        weights=ObjectiveWeights(preferred_zone=0, companion=0, stability=0),
    )

    breakdown = evaluate_objective(problem, seats({"a": "g1", "b": "g1"}))

    assert [t.satisfied for t in breakdown.terms] == [1, 1, 0]
    assert breakdown.total == 0


# --- the solver optimises, but never at the expense of hard constraints -------------------


def test_preferred_zone_steers_the_guest() -> None:
    problem = SolverInput(
        guests=guests("a"), tables=TABLES, zone_preferences=(zone_pref("a", "G"),)
    )

    result = solved(problem)

    assert result.status is SolverStatus.OPTIMAL
    assert result.assignment_map() == {"a": "g1"}
    assert result.objective_value == 10


def test_companions_are_seated_together() -> None:
    problem = SolverInput(
        guests=guests(*"abcd"),
        tables=(SolverTable("t1", 2), SolverTable("t2", 2)),
        companion_preferences=(wish("a", "c"), wish("b", "d")),
    )

    seating = solved(problem).assignment_map()

    assert seating["a"] == seating["c"] and seating["b"] == seating["d"]


@pytest.mark.parametrize(
    ("weights", "a_sits_at"),
    [
        (ObjectiveWeights(preferred_zone=10, companion=30), "h1"),  # companion wins
        (ObjectiveWeights(preferred_zone=30, companion=10), "g1"),  # zone wins
    ],
)
def test_the_heavier_preference_wins_a_conflict(weights: ObjectiveWeights, a_sits_at: str) -> None:
    # a wants zone G and wants to sit with b, but b is pinned to the hall.
    problem = SolverInput(
        guests=guests("a", "b"),
        tables=TABLES,
        pins=(SolverPin("p", "b", "h1"),),
        zone_preferences=(zone_pref("a", "G"),),
        companion_preferences=(wish("a", "b"),),
        weights=weights,
    )

    assert solved(problem).assignment_map()["a"] == a_sits_at


def test_hard_constraints_beat_any_reward() -> None:
    huge = ObjectiveWeights(preferred_zone=1_000_000, companion=1_000_000, stability=0)
    problem = SolverInput(
        guests=guests(*"abc", accessible="c"),
        tables=(
            SolverTable("g1", 1, zone_id="G"),  # one seat, not accessible
            SolverTable("h1", 3, zone_id="H", is_accessible=True),
        ),
        keep_apart=(SolverRelationship("k", ("a", "b")),),
        zone_preferences=(zone_pref("a", "G"), zone_pref("b", "G"), zone_pref("c", "G")),
        companion_preferences=(wish("a", "b"),),  # contradicts keep-apart
        weights=huge,
    )

    result = solved(problem)

    breakdown = result.objective
    assert breakdown is not None
    assert breakdown.term(ZONE).satisfied == 1  # only one seat in G; c may not take it
    assert breakdown.term(COMPANION).satisfied == 0
    assert result.assignment_map()["c"] == "h1"


def test_no_preferences_no_baseline_gives_a_zero_objective() -> None:
    result = solved(SolverInput(guests=guests("a", "b"), tables=TABLES))

    assert result.status is SolverStatus.OPTIMAL
    assert result.objective_value == 0 and result.best_bound == 0
    assert all(t.evaluated == 0 for t in result.objective.terms)  # type: ignore[union-attr]


def test_all_weights_zero_leaves_a_feasibility_problem() -> None:
    problem = SolverInput(
        guests=guests("a"),
        tables=TABLES,
        zone_preferences=(zone_pref("a", "G"),),
        weights=ObjectiveWeights(preferred_zone=0, companion=0, stability=0),
    )

    result = solved(problem)

    assert result.objective_value == 0


# --- replanning stability ----------------------------------------------------------------


def test_without_a_baseline_nothing_is_penalised() -> None:
    result = solved(SolverInput(guests=guests(*"abc"), tables=TABLES))

    stability = result.objective.term(STABILITY)  # type: ignore[union-attr]
    assert (stability.evaluated, stability.contribution) == (0, 0)


def test_guests_stay_at_their_baseline_tables() -> None:
    baseline = {"a": "h2", "b": "g1", "c": "h1", "d": "h2"}
    problem = SolverInput(guests=guests(*"abcd"), tables=TABLES, baseline=seats(baseline))

    result = solved(problem)

    assert result.assignment_map() == baseline
    assert result.objective_value == 0


def test_only_unavoidable_moves_are_made() -> None:
    # h1 shrank from 3 to 2 seats: exactly one of a, b, c must move.
    problem = SolverInput(
        guests=guests(*"abcd"),
        tables=(SolverTable("h1", 2), SolverTable("h2", 2)),
        baseline=seats({"a": "h1", "b": "h1", "c": "h1", "d": "h2"}),
    )

    result = solved(problem)

    stability = result.objective.term(STABILITY)  # type: ignore[union-attr]
    assert (stability.evaluated, stability.satisfied) == (4, 3)
    assert result.objective_value == -30
    assert result.assignment_map()["d"] == "h2"


def test_stability_outweighs_a_preference_by_default_and_can_be_relaxed() -> None:
    base: dict[str, Any] = {
        "guests": guests("a"),
        "tables": TABLES,
        "zone_preferences": (zone_pref("a", "G"),),
        "baseline": seats({"a": "h1"}),
    }

    default = solved(SolverInput(**base))
    relaxed = solved(SolverInput(**base, weights=ObjectiveWeights(stability=5)))

    assert default.assignment_map() == {"a": "h1"}  # move costs 30 > zone reward 10
    assert default.objective_value == 0
    assert relaxed.assignment_map() == {"a": "g1"}  # move costs 5 < 10
    assert relaxed.objective_value == 10 - 5


def test_forced_move_is_free() -> None:
    problem = SolverInput(
        guests=guests("a"),
        tables=(SolverTable("old", 2, is_active=False), SolverTable("new", 2)),
        baseline=seats({"a": "old"}),
    )

    result = solved(problem)

    assert result.objective_value == 0
    assert dict(result.objective.term(STABILITY).details)["rule_forced_moves"] == 1  # type: ignore[union-attr]


def test_moves_made_necessary_by_a_combination_of_rules_are_penalised() -> None:
    # Documented limitation: a newly required household was split in the
    # baseline. Each seat is allowed on its own, so neither guest is
    # rule-forced, yet one of them must move and that move is penalised.
    problem = SolverInput(
        guests=guests("a", "b"),
        tables=(SolverTable("t1", 2), SolverTable("t2", 2)),
        households=(SolverHousehold("h", ("a", "b")),),
        baseline=seats({"a": "t1", "b": "t2"}),
    )

    result = solved(problem)

    stability = result.objective.term(STABILITY)  # type: ignore[union-attr]
    assert dict(stability.details)["rule_forced_moves"] == 0
    assert (stability.evaluated, stability.satisfied) == (2, 1)  # the fewest possible moves
    assert result.objective_value == -30


# --- determinism and ordering -------------------------------------------------------------


def _shuffled(problem: SolverInput, rng: random.Random) -> SolverInput:
    def mix(items: tuple[Any, ...]) -> tuple[Any, ...]:
        listed = list(items)
        rng.shuffle(listed)
        return tuple(listed)

    return SolverInput(
        guests=mix(problem.guests),
        tables=mix(problem.tables),
        keep_apart=mix(problem.keep_apart),
        zone_preferences=mix(problem.zone_preferences),
        companion_preferences=mix(problem.companion_preferences),
        baseline=mix(problem.baseline),
        weights=problem.weights,
    )


def test_input_order_does_not_change_the_objective() -> None:
    problem = SolverInput(
        guests=guests(*"abcdef"),
        tables=(*TABLES, SolverTable("g2", 2, zone_id="G")),
        keep_apart=(SolverRelationship("k", ("a", "f")),),
        zone_preferences=(zone_pref("a", "G"), zone_pref("c", "H"), zone_pref("e", "G")),
        companion_preferences=(wish("a", "b"), wish("b", "a"), wish("c", "d"), wish("f", "e")),
        baseline=seats({"a": "h1", "b": "h1", "c": "h2", "e": "g1"}),
    )
    plan = seats({"a": "g1", "b": "g1", "c": "h1", "d": "h1", "e": "g2", "f": "h2"})
    rng = random.Random(5)
    reference = solved(problem)

    for _ in range(5):
        shuffled = _shuffled(problem, rng)
        assert evaluate_objective(shuffled, plan) == evaluate_objective(problem, plan)
        result = solved(shuffled)
        assert result.status is SolverStatus.OPTIMAL
        assert result.objective_value == reference.objective_value


def test_identical_inputs_give_identical_results() -> None:
    problem = SolverInput(
        guests=guests(*"abcdefgh"),
        tables=(*TABLES, SolverTable("g2", 2, zone_id="G")),
        zone_preferences=(zone_pref("a", "G"), zone_pref("b", "G"), zone_pref("c", "G")),
        companion_preferences=(wish("d", "e"), wish("f", "g")),
    )

    runs = {(r.assignments, r.objective) for r in (solve(problem, PARAMS) for _ in range(3))}

    assert len(runs) == 1


# --- consistency check and input validation ------------------------------------------------


def test_a_mismatching_solver_value_is_an_internal_error() -> None:
    problem = SolverInput(
        guests=guests("a"), tables=TABLES, zone_preferences=(zone_pref("a", "G"),)
    )
    breakdown = evaluate_objective(problem, seats({"a": "g1"}))

    check_objective_value(breakdown, 10.0)
    with pytest.raises(ObjectiveVerificationError) as excinfo:
        check_objective_value(breakdown, 20.0)
    assert excinfo.value.details == {"solver_value": 20.0, "evaluated_value": 10}


@pytest.mark.parametrize(
    "kwargs",
    [
        {"preferred_zone": -1},
        {"companion": 1.5},
        {"stability": True},
        {"preferred_zone": 1_000_001},
    ],
)
def test_invalid_weights_are_rejected(kwargs: dict[str, Any]) -> None:
    with pytest.raises(SolverInputError):
        ObjectiveWeights(**kwargs)


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({"zone_preferences": (zone_pref("zz", "G"),)}, "unknown guest"),
        ({"zone_preferences": (zone_pref("x", "G"),)}, "excluded guest"),
        (
            {"zone_preferences": (zone_pref("a", "G"), SolverZonePreference("z2", "a", "H"))},
            "more than one preferred zone",
        ),
        ({"zone_preferences": (SolverZonePreference("z", "a", ""),)}, "zone_id must be"),
        ({"companion_preferences": (wish("a", "a"),)}, "own companion"),
        ({"companion_preferences": (wish("a", "x"),)}, "excluded guest"),
        (
            {"companion_preferences": (wish("a", "b"), SolverCompanionPreference("c2", "a", "b"))},
            "repeated companion",
        ),
        ({"baseline": seats({"a": "t9"})}, "unknown table"),
        ({"baseline": seats({"x": "g1"})}, "excluded guest"),
        (
            {"baseline": (SolverAssignment("a", "g1"), SolverAssignment("a", "h1"))},
            "more than once",
        ),
        ({"tables": (SolverTable("g1", 2, zone_id=""),)}, "zone_id must be None"),
        ({"weights": {"preferred_zone": 1}}, "weights must be ObjectiveWeights"),
        ({"zone_preferences": [zone_pref("a", "G")]}, "must be a tuple"),
    ],
)
def test_malformed_objective_inputs_are_rejected(overrides: dict[str, Any], fragment: str) -> None:
    values: dict[str, Any] = {
        "guests": guests("a", "b"),
        "tables": TABLES,
        "excluded_guest_ids": frozenset({"x"}),
        **overrides,
    }
    with pytest.raises(SolverInputError) as excinfo:
        SolverInput(**values)

    assert any(fragment in problem for problem in excinfo.value.problems), excinfo.value.problems


def test_solver_results_with_a_solution_carry_a_breakdown() -> None:
    from app.core.exceptions import SolverInternalError
    from app.solver import SolverMetrics

    with pytest.raises(SolverInternalError):
        SolverResult(SolverStatus.OPTIMAL, SolverMetrics(wall_time_seconds=0.0))
