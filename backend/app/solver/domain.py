"""Plain, immutable types for the seating optimization engine.

The solver package is independent of the database, the ORM and the web layer:
services translate an input snapshot into a :class:`SolverInput` and translate
a :class:`SolverResult` back into plans. Identifiers are opaque, stable strings
(the services use entity UUIDs).

``SolverInput`` contains only the *included* guests (BR-ATT-2) and only the
hard constraints that apply to them: the caller has already dropped items that
involve excluded guests and reported them (BR-INC-1/2). A reference to an
excluded or unknown guest is therefore malformed input, not something to
ignore silently.

Hard-constraint mapping (docs/domain-specification.md §4.3):

=============  =====================================================
BR-HC-1        every guest in ``guests`` is seated exactly once
BR-HC-2        table ``capacity``; inactive tables have no capacity
BR-HC-3        ``households`` (required grouping only)
BR-HC-4        ``keep_apart``
BR-HC-5        ``SolverGuest.requires_accessible_seating``
BR-HC-6        ``pins``
BR-HC-7        ``locks`` (D28): each lock carries the guest set its table
               must hold exactly, already resolved by the caller from the
               lock reference (baseline or base plan), still-included guests
               only. No lock reference (initial run) means no locks.
=============  =====================================================
"""

import math
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from app.core.exceptions import SolverInternalError

# CP-SAT stores the random seed as a signed 32-bit integer.
MAX_RANDOM_SEED = 2**31 - 1


class SolverInputError(SolverInternalError):
    """The solver input or parameters are malformed (a caller defect)."""

    def __init__(self, problems: Iterable[str]) -> None:
        listed = list(problems)
        super().__init__("The solver input is malformed.", details={"problems": listed})
        self.problems = listed


class SolverStatus(StrEnum):
    """Outcome of one solve.

    ``MODEL_INVALID`` is a defect in Baithak, not a solver status of a run
    (BR-SOL-5): services record the run as ``FAILED`` with that failure code.
    """

    OPTIMAL = "OPTIMAL"
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    UNKNOWN = "UNKNOWN"
    MODEL_INVALID = "MODEL_INVALID"


SOLUTION_STATUSES = frozenset({SolverStatus.OPTIMAL, SolverStatus.FEASIBLE})


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_id(problems: list[str], kind: str, value: object) -> None:
    if not isinstance(value, str) or not value.strip():
        problems.append(f"{kind} id must be a non-empty string")


def _check_unique(problems: list[str], kind: str, ids: Iterable[str]) -> None:
    duplicates = sorted(i for i, n in Counter(ids).items() if n > 1)
    if duplicates:
        problems.append(f"duplicate {kind} ids: {duplicates}")


@dataclass(frozen=True, slots=True)
class SolverGuest:
    """An included guest; one guest occupies one seat (BR-SEAT-1)."""

    id: str
    requires_accessible_seating: bool = False


@dataclass(frozen=True, slots=True)
class SolverTable:
    id: str
    capacity: int
    is_active: bool = True
    is_accessible: bool = False


@dataclass(frozen=True, slots=True)
class SolverHousehold:
    """A household with *required* grouping and its included members (BR-HC-3)."""

    id: str
    member_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SolverRelationship:
    """A keep-apart relationship: two guests who never share a table (BR-HC-4).

    Keep-apart is the only *hard* relationship. Companion wishes are soft
    preferences (BR-SP-2), a later stage, and are not represented here.
    """

    id: str
    guest_ids: tuple[str, str]


@dataclass(frozen=True, slots=True)
class SolverPin:
    """A guest who must sit at a specific table (BR-HC-6)."""

    id: str
    guest_id: str
    table_id: str


@dataclass(frozen=True, slots=True)
class SolverTableLock:
    """A locked table and the exact guest set it must hold (BR-HC-7, D28).

    ``guest_ids`` may be empty: the table then stays empty (seats freed by
    excluded guests are not refilled).
    """

    id: str
    table_id: str
    guest_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SolverParameters:
    """Execution settings for one solve.

    Configured limits (BR-LIM) are enforced by the services before a solve;
    the engine applies exactly what it is given.
    """

    time_limit_seconds: float
    num_workers: int = 1
    random_seed: int = 0

    def __post_init__(self) -> None:
        problems: list[str] = []
        limit = self.time_limit_seconds
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int | float)
            or not math.isfinite(limit)
            or limit <= 0
        ):
            problems.append("time_limit_seconds must be a finite number > 0")
        if not _is_int(self.num_workers) or self.num_workers < 1:
            problems.append("num_workers must be an integer >= 1")
        if not _is_int(self.random_seed) or not 0 <= self.random_seed <= MAX_RANDOM_SEED:
            problems.append(f"random_seed must be an integer in [0, {MAX_RANDOM_SEED}]")
        if problems:
            raise SolverInputError(problems)


@dataclass(frozen=True, slots=True)
class SolverInput:
    """One seating problem. Validated on construction; raises SolverInputError."""

    guests: tuple[SolverGuest, ...]
    tables: tuple[SolverTable, ...]
    households: tuple[SolverHousehold, ...] = ()
    keep_apart: tuple[SolverRelationship, ...] = ()
    pins: tuple[SolverPin, ...] = ()
    excluded_guest_ids: frozenset[str] = frozenset()
    locks: tuple[SolverTableLock, ...] = ()

    def __post_init__(self) -> None:
        problems = _input_problems(self)
        if problems:
            raise SolverInputError(problems)

    @property
    def guest_by_id(self) -> dict[str, SolverGuest]:
        return {g.id: g for g in self.guests}

    @property
    def table_by_id(self) -> dict[str, SolverTable]:
        return {t.id: t for t in self.tables}


def _input_problems(problem: SolverInput) -> list[str]:
    problems: list[str] = []
    for name in ("guests", "tables", "households", "keep_apart", "pins", "locks"):
        if not isinstance(getattr(problem, name), tuple):
            problems.append(f"{name} must be a tuple")
    if not isinstance(problem.excluded_guest_ids, frozenset):
        problems.append("excluded_guest_ids must be a frozenset")
    if problems:
        return problems

    for guest in problem.guests:
        _check_id(problems, "guest", guest.id)
        if not isinstance(guest.requires_accessible_seating, bool):
            problems.append(f"guest {guest.id!r}: requires_accessible_seating must be a bool")
    for table in problem.tables:
        _check_id(problems, "table", table.id)
        if not _is_int(table.capacity) or table.capacity < 1:
            problems.append(f"table {table.id!r}: capacity must be an integer >= 1")
        if not isinstance(table.is_active, bool) or not isinstance(table.is_accessible, bool):
            problems.append(f"table {table.id!r}: is_active and is_accessible must be bools")
    for kind, items in (
        ("guest", problem.guests),
        ("table", problem.tables),
        ("household", problem.households),
        ("keep-apart", problem.keep_apart),
        ("pin", problem.pins),
        ("lock", problem.locks),
    ):
        _check_unique(problems, kind, (item.id for item in items))

    guests = {g.id for g in problem.guests}
    tables = {t.id for t in problem.tables}
    excluded_and_included = sorted(guests & problem.excluded_guest_ids)
    if excluded_and_included:
        problems.append(f"guests both included and excluded: {excluded_and_included}")

    def check_guest(owner: str, guest_id: str) -> None:
        if guest_id in problem.excluded_guest_ids:
            problems.append(f"{owner} references excluded guest {guest_id!r}")
        elif guest_id not in guests:
            problems.append(f"{owner} references unknown guest {guest_id!r}")

    for household in problem.households:
        _check_id(problems, "household", household.id)
        owner = f"household {household.id!r}"
        if not isinstance(household.member_ids, tuple) or not household.member_ids:
            problems.append(f"{owner} must have a non-empty tuple of members")
            continue
        if len(set(household.member_ids)) != len(household.member_ids):
            problems.append(f"{owner} lists a member twice")
        for member in household.member_ids:
            check_guest(owner, member)
    for pair in problem.keep_apart:
        _check_id(problems, "keep-apart", pair.id)
        owner = f"keep-apart {pair.id!r}"
        if not isinstance(pair.guest_ids, tuple) or len(pair.guest_ids) != 2:
            problems.append(f"{owner} must name exactly two guests")
            continue
        if pair.guest_ids[0] == pair.guest_ids[1]:
            problems.append(f"{owner} names the same guest twice")
        for guest_id in pair.guest_ids:
            check_guest(owner, guest_id)
    for pin in problem.pins:
        _check_id(problems, "pin", pin.id)
        owner = f"pin {pin.id!r}"
        check_guest(owner, pin.guest_id)
        if pin.table_id not in tables:
            problems.append(f"{owner} references unknown table {pin.table_id!r}")
    locked_tables: Counter[str] = Counter()
    locked_guests: Counter[str] = Counter()
    for lock in problem.locks:
        _check_id(problems, "lock", lock.id)
        owner = f"lock {lock.id!r}"
        if lock.table_id not in tables:
            problems.append(f"{owner} references unknown table {lock.table_id!r}")
        locked_tables[lock.table_id] += 1
        if not isinstance(lock.guest_ids, tuple):
            problems.append(f"{owner} must have a tuple of guests")
            continue
        if len(set(lock.guest_ids)) != len(lock.guest_ids):
            problems.append(f"{owner} lists a guest twice")
        for guest_id in set(lock.guest_ids):
            check_guest(owner, guest_id)
            locked_guests[guest_id] += 1
    twice_locked_tables = sorted(t for t, n in locked_tables.items() if n > 1)
    if twice_locked_tables:
        problems.append(f"tables with more than one lock: {twice_locked_tables}")
    twice_locked_guests = sorted(g for g, n in locked_guests.items() if n > 1)
    if twice_locked_guests:
        problems.append(f"guests in more than one lock: {twice_locked_guests}")
    return problems


@dataclass(frozen=True, slots=True)
class SolverAssignment:
    guest_id: str
    table_id: str


@dataclass(frozen=True, slots=True)
class PrecheckFinding:
    """A condition that proves the problem infeasible before CP-SAT runs.

    Distinct from an infeasibility *diagnosis* (BR-SOL-6, a later stage):
    findings are sound but neither complete nor proven minimal.
    """

    code: str
    guest_ids: tuple[str, ...] = ()
    table_ids: tuple[str, ...] = ()
    constraint_ids: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "guest_ids": list(self.guest_ids),
            "table_ids": list(self.table_ids),
            "constraint_ids": list(self.constraint_ids),
        }


@dataclass(frozen=True, slots=True)
class SolverMetrics:
    """Measurements of one solve. CP-SAT counters are None if CP-SAT did not run.

    Plan-quality metrics (preference satisfaction, stability; BR-SP-6) depend
    on soft preferences and are added with them.
    """

    wall_time_seconds: float
    num_conflicts: int | None = None
    num_branches: int | None = None
    deterministic_time: float | None = None


@dataclass(frozen=True, slots=True)
class SolverResult:
    status: SolverStatus
    metrics: SolverMetrics
    assignments: tuple[SolverAssignment, ...] = ()
    objective_value: float | None = None
    best_bound: float | None = None
    precheck_findings: tuple[PrecheckFinding, ...] = field(default=())

    def __post_init__(self) -> None:
        if self.status not in SOLUTION_STATUSES and self.assignments:
            raise SolverInternalError("Only OPTIMAL or FEASIBLE results carry assignments.")
        if self.precheck_findings and self.status is not SolverStatus.INFEASIBLE:
            raise SolverInternalError("Precheck findings imply an INFEASIBLE result.")

    @property
    def has_solution(self) -> bool:
        return self.status in SOLUTION_STATUSES

    def assignment_map(self) -> Mapping[str, str]:
        return {a.guest_id: a.table_id for a in self.assignments}
