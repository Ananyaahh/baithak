"""Seeded brute-force cross-check of the precheck, the CP-SAT engine and the verifier.

For small random events every possible seating is enumerated. This proves on
each instance that:

* a precheck finding only ever appears for a truly infeasible event (soundness);
* CP-SAT finds a plan exactly when one exists, and every plan it returns passes
  the verifier;
* the verifier's result does not depend on the order of its input.
"""

import itertools
import random

from app.solver import (
    SolverAssignment,
    SolverGuest,
    SolverHousehold,
    SolverInput,
    SolverParameters,
    SolverPin,
    SolverRelationship,
    SolverStatus,
    SolverTable,
    SolverTableLock,
    precheck,
    solve,
    verify_assignments,
)

PARAMS = SolverParameters(time_limit_seconds=10.0, num_workers=1, random_seed=0)
INSTANCES = 1000


def random_instance(rng: random.Random) -> SolverInput:
    ids = [f"g{i}" for i in range(rng.randint(0, 5))]
    tables = tuple(
        SolverTable(f"t{j}", rng.randint(1, 3), rng.random() < 0.85, rng.random() < 0.5)
        for j in range(rng.randint(0, 3))
    )
    guests = tuple(SolverGuest(g, rng.random() < 0.25) for g in ids)
    households, used = [], set[str]()
    for k in range(rng.randint(0, 2)):
        free = [g for g in ids if g not in used]
        if len(free) >= 2:
            members = tuple(rng.sample(free, rng.randint(2, min(3, len(free)))))
            used |= set(members)
            households.append(SolverHousehold(f"h{k}", members))
    keep_apart = tuple(
        SolverRelationship(f"k{k}", tuple(rng.sample(ids, 2)))  # type: ignore[arg-type]
        for k in range(rng.randint(0, 2) if len(ids) >= 2 else 0)
    )
    pins = tuple(
        SolverPin(f"p{k}", g, rng.choice(tables).id)
        for k, g in enumerate(rng.sample(ids, min(len(ids), rng.randint(0, 2))) if tables else [])
    )
    locks, locked = [], set[str]()
    for table in tables:
        if rng.random() < 0.35:
            free = [g for g in ids if g not in locked]
            members = tuple(rng.sample(free, rng.randint(0, min(len(free), table.capacity + 1))))
            locked |= set(members)
            locks.append(SolverTableLock(f"L{table.id}", table.id, members))
    return SolverInput(
        guests=guests,
        tables=tables,
        households=tuple(households),
        keep_apart=keep_apart,
        pins=pins,
        excluded_guest_ids=frozenset({"x"}),
        locks=tuple(locks),
    )


def test_precheck_solver_and_verifier_agree_with_brute_force() -> None:
    rng = random.Random(2026)
    findings_seen = infeasible_seen = 0
    for _ in range(INSTANCES):
        problem = random_instance(rng)
        table_ids = [t.id for t in problem.tables]
        feasible = False
        for combo in itertools.product(table_ids, repeat=len(problem.guests)):
            plan = [SolverAssignment(g.id, t) for g, t in zip(problem.guests, combo, strict=True)]
            violations = verify_assignments(problem, plan)
            shuffled = plan[:]
            rng.shuffle(shuffled)
            assert verify_assignments(problem, shuffled) == violations  # order-independent
            if not violations:
                feasible = True
                break
        feasible = feasible or not problem.guests

        findings = precheck(problem)
        assert not (findings and feasible), (problem, findings)  # never a false proof
        result = solve(problem, PARAMS)
        assert result.status is (SolverStatus.OPTIMAL if feasible else SolverStatus.INFEASIBLE)
        if result.has_solution:
            assert verify_assignments(problem, result.assignments) == ()
        findings_seen += bool(findings)
        infeasible_seen += not feasible

    # The sample must exercise both outcomes, or the test proves little.
    assert findings_seen > 20 and INSTANCES - infeasible_seen > 20
