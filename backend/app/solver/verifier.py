"""The single implementation of the hard-constraint rules for a seating plan.

BR-VAL-1 requires one plan validator. This module is it: the CP-SAT engine
runs it on every solution, and the service entry point
(``app.services.plan_validation``) runs it for solver results and manual
edits after translating the snapshot into a :class:`SolverInput`.

It is plain Python with no CP-SAT, so a defect in the model builder cannot
hide itself. Assignments are (guest, table) pairs, not a mapping, so that a
guest seated twice is detectable.

Violations are returned in a deterministic order that does not depend on the
order of the input: by rule (in the order below), then by the sorted IDs
involved. Rule codes and the ``as_dict`` shape are part of the API contract of
manual edits (HTTP 422 details) and must stay stable.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from app.core.exceptions import SolverInternalError
from app.solver.domain import SolverAssignment, SolverInput

UNSEATED_GUEST = "UNSEATED_GUEST"  # BR-HC-1
GUEST_SEATED_MORE_THAN_ONCE = "GUEST_SEATED_MORE_THAN_ONCE"  # BR-HC-1
EXCLUDED_GUEST_SEATED = "EXCLUDED_GUEST_SEATED"  # BR-ATT-2
UNKNOWN_GUEST = "UNKNOWN_GUEST"
UNKNOWN_TABLE = "UNKNOWN_TABLE"
INACTIVE_TABLE = "INACTIVE_TABLE"  # BR-HC-2
CAPACITY_EXCEEDED = "CAPACITY_EXCEEDED"  # BR-HC-2
HOUSEHOLD_SPLIT = "HOUSEHOLD_SPLIT"  # BR-HC-3
KEEP_APART = "KEEP_APART"  # BR-HC-4
ACCESSIBILITY = "ACCESSIBILITY"  # BR-HC-5
PIN = "PIN"  # BR-HC-6
LOCK = "LOCK"  # BR-HC-7


@dataclass(frozen=True, slots=True)
class Violation:
    """One broken rule. ``constraint_id`` names the household, keep-apart
    pair, pin or lock involved; it is kept for diagnosis and logging and is not
    part of the ``as_dict`` API shape."""

    rule: str
    guest_ids: tuple[str, ...] = ()
    table_ids: tuple[str, ...] = ()
    constraint_id: str | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "rule": self.rule,
            "guest_ids": list(self.guest_ids),
            "table_ids": list(self.table_ids),
        }


class SolutionVerificationError(SolverInternalError):
    """A solution produced by the engine violates a hard constraint."""

    def __init__(self, violations: Iterable[Violation]) -> None:
        listed = tuple(violations)
        super().__init__(
            "The solver produced an invalid seating plan.",
            details={"violations": [v.as_dict() for v in listed]},
        )
        self.violations = listed


def verify_assignments(
    problem: SolverInput, assignments: Iterable[SolverAssignment]
) -> tuple[Violation, ...]:
    """Return every hard-constraint violation; an empty tuple means valid."""
    guests = problem.guest_by_id
    tables = problem.table_by_id
    seat_count = Counter[str]()
    tables_of: dict[str, set[str]] = defaultdict(set)  # included guest -> tables
    occupants: dict[str, set[str]] = defaultdict(set)  # table -> included guests
    occupancy = Counter[str]()  # table -> seats taken by included guests
    at_table: dict[str, set[str]] = defaultdict(set)  # table -> every guest seated there
    excluded: list[tuple[str, str]] = []
    unknown: list[tuple[str, str]] = []

    for assignment in assignments:
        guest_id, table_id = assignment.guest_id, assignment.table_id
        at_table[table_id].add(guest_id)
        if guest_id in problem.excluded_guest_ids:
            excluded.append((guest_id, table_id))
        elif guest_id not in guests:
            unknown.append((guest_id, table_id))
        else:
            seat_count[guest_id] += 1
            tables_of[guest_id].add(table_id)
            occupants[table_id].add(guest_id)
            occupancy[table_id] += 1

    violations: list[Violation] = []
    # BR-HC-1
    for guest_id in sorted(guests):
        if seat_count[guest_id] == 0:
            violations.append(Violation(UNSEATED_GUEST, (guest_id,)))
    for guest_id in sorted(g for g, n in seat_count.items() if n > 1):
        violations.append(
            Violation(GUEST_SEATED_MORE_THAN_ONCE, (guest_id,), tuple(sorted(tables_of[guest_id])))
        )
    for guest_id, table_id in sorted(excluded):
        violations.append(Violation(EXCLUDED_GUEST_SEATED, (guest_id,), (table_id,)))
    for guest_id, table_id in sorted(unknown):
        violations.append(Violation(UNKNOWN_GUEST, (guest_id,), (table_id,)))
    # BR-HC-2 (and tables that do not exist)
    for table_id in sorted(occupants):
        seated = tuple(sorted(occupants[table_id]))
        table = tables.get(table_id)
        if table is None:
            violations.append(Violation(UNKNOWN_TABLE, seated, (table_id,)))
        elif not table.is_active:
            violations.append(Violation(INACTIVE_TABLE, seated, (table_id,)))
        elif occupancy[table_id] > table.capacity:
            violations.append(Violation(CAPACITY_EXCEEDED, seated, (table_id,)))
    # BR-HC-3: members that are seated at all share a single table.
    for household in sorted(problem.households, key=lambda h: h.id):
        used = set().union(*(tables_of[m] for m in household.member_ids))
        if len(used) > 1:
            violations.append(
                Violation(
                    HOUSEHOLD_SPLIT,
                    tuple(sorted(household.member_ids)),
                    tuple(sorted(used)),
                    household.id,
                )
            )
    # BR-HC-4
    for pair in sorted(problem.keep_apart, key=lambda p: p.id):
        first, second = pair.guest_ids
        shared = tables_of[first] & tables_of[second]
        if shared:
            violations.append(Violation(KEEP_APART, pair.guest_ids, tuple(sorted(shared)), pair.id))
    # BR-HC-5
    for guest_id in sorted(guests):
        if not guests[guest_id].requires_accessible_seating:
            continue
        for table_id in sorted(tables_of[guest_id]):
            table = tables.get(table_id)
            if table is not None and not table.is_accessible:
                violations.append(Violation(ACCESSIBILITY, (guest_id,), (table_id,)))
    # BR-HC-6
    for pin in sorted(problem.pins, key=lambda p: p.id):
        seated_at = tables_of[pin.guest_id]
        if seated_at and seated_at != {pin.table_id}:
            violations.append(Violation(PIN, (pin.guest_id,), (pin.table_id,), pin.id))
    # BR-HC-7 (D28): the table holds exactly the lock's guest set.
    for lock in sorted(problem.locks, key=lambda lk: lk.id):
        difference = set(lock.guest_ids) ^ at_table[lock.table_id]
        if difference:
            violations.append(Violation(LOCK, tuple(sorted(difference)), (lock.table_id,), lock.id))
    return tuple(violations)


def ensure_valid(problem: SolverInput, assignments: Iterable[SolverAssignment]) -> None:
    """Raise :class:`SolutionVerificationError` if any hard constraint is violated."""
    violations = verify_assignments(problem, assignments)
    if violations:
        raise SolutionVerificationError(violations)
