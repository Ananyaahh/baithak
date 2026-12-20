"""Seeded brute-force cross-check of the objective (P3.1).

For small random events with random preferences, baselines and weights, every
possible seating is enumerated. This proves on each instance that:

* CP-SAT's OPTIMAL objective equals the best objective over all valid plans;
* the returned plan is valid and its breakdown is the independent evaluation;
* the breakdown's total is the sum of its terms, and each term's contribution
  is its weight times its satisfied (or, for stability, unsatisfied) count.
"""

import itertools
import random

from app.solver import (
    ObjectiveTermKey,
    ObjectiveWeights,
    SolverAssignment,
    SolverCompanionPreference,
    SolverGuest,
    SolverInput,
    SolverParameters,
    SolverPin,
    SolverRelationship,
    SolverStatus,
    SolverTable,
    SolverTableLock,
    SolverZonePreference,
    evaluate_objective,
    solve,
    verify_assignments,
)

PARAMS = SolverParameters(time_limit_seconds=10.0, num_workers=1, random_seed=0)
INSTANCES = 600
ZONES = ("A", "B")


def random_instance(rng: random.Random) -> SolverInput:
    ids = [f"g{i}" for i in range(rng.randint(1, 5))]
    tables = tuple(
        SolverTable(
            f"t{j}",
            rng.randint(1, 3),
            is_active=rng.random() < 0.85,
            is_accessible=rng.random() < 0.5,
            zone_id=rng.choice((*ZONES, None)),
        )
        for j in range(rng.randint(1, 3))
    )
    guests = tuple(SolverGuest(g, rng.random() < 0.2) for g in ids)
    keep_apart = tuple(
        SolverRelationship(f"k{k}", tuple(rng.sample(ids, 2)))  # type: ignore[arg-type]
        for k in range(rng.randint(0, 1) if len(ids) >= 2 else 0)
    )
    pins = tuple(
        SolverPin(f"p{k}", g, rng.choice(tables).id)
        for k, g in enumerate(rng.sample(ids, rng.randint(0, 1)))
    )
    locks = tuple(
        SolverTableLock(f"L{t.id}", t.id, tuple(rng.sample(ids, rng.randint(0, 1))))
        for t in tables[:1]
        if rng.random() < 0.2
    )
    zone_preferences = tuple(
        SolverZonePreference(f"z{g}", g, rng.choice(ZONES)) for g in ids if rng.random() < 0.5
    )
    ordered_pairs = [(a, b) for a in ids for b in ids if a != b]
    companions = tuple(
        SolverCompanionPreference(f"c{a}{b}", a, b)
        for a, b in rng.sample(ordered_pairs, min(len(ordered_pairs), rng.randint(0, 4)))
    )
    baseline = tuple(SolverAssignment(g, rng.choice(tables).id) for g in ids if rng.random() < 0.6)
    weights = ObjectiveWeights(
        preferred_zone=rng.choice((0, 1, 5, 10)),
        companion=rng.choice((0, 1, 5, 10)),
        stability=rng.choice((0, 1, 7, 30)),
    )
    return SolverInput(
        guests=guests,
        tables=tables,
        keep_apart=keep_apart,
        pins=pins,
        locks=locks,
        excluded_guest_ids=frozenset({"x"}),
        zone_preferences=zone_preferences,
        companion_preferences=companions,
        baseline=baseline,
        weights=weights,
    )


def test_cp_sat_optimum_equals_brute_force_optimum() -> None:
    rng = random.Random(3101)
    solved = nonzero = 0
    for _ in range(INSTANCES):
        problem = random_instance(rng)
        best: int | None = None
        for combo in itertools.product([t.id for t in problem.tables], repeat=len(problem.guests)):
            plan = [SolverAssignment(g.id, t) for g, t in zip(problem.guests, combo, strict=True)]
            if verify_assignments(problem, plan):
                continue
            total = evaluate_objective(problem, plan).total
            best = total if best is None else max(best, total)

        result = solve(problem, PARAMS)
        if best is None:
            assert result.status is SolverStatus.INFEASIBLE
            continue
        assert result.status is SolverStatus.OPTIMAL
        assert verify_assignments(problem, result.assignments) == ()
        breakdown = result.objective
        assert breakdown is not None
        assert breakdown == evaluate_objective(problem, result.assignments)
        assert result.objective_value == breakdown.total == best, problem
        assert breakdown.total == sum(t.contribution for t in breakdown.terms)
        for term in breakdown.terms:
            assert term.satisfied + term.unsatisfied == term.evaluated
            count = term.unsatisfied if term.key is ObjectiveTermKey.STABILITY else term.satisfied
            sign = -1 if term.key is ObjectiveTermKey.STABILITY else 1
            assert term.contribution == sign * term.weight * count
        solved += 1
        nonzero += best != 0

    # The sample must exercise real trade-offs, or the test proves little.
    assert solved > 200 and nonzero > 100
