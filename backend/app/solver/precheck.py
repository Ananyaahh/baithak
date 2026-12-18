"""Checks that *prove* infeasibility before CP-SAT runs.

Every finding here is a sufficient condition for "no plan satisfies all hard
constraints"; a merely suspicious configuration is never reported. An empty
result proves nothing: CP-SAT decides. Findings are not an infeasibility
diagnosis (BR-SOL-6): they are neither complete nor proven minimal, and a
problem CP-SAT proves infeasible may have no finding at all.

Required households are merged into *groups* (guests that must share a table;
a guest in two required households joins both into one group). Every guest is
in exactly one group, possibly alone.
"""

from collections import defaultdict

from app.solver.domain import PrecheckFinding, SolverInput, SolverTable

INSUFFICIENT_CAPACITY = "INSUFFICIENT_CAPACITY"
INSUFFICIENT_ACCESSIBLE_CAPACITY = "INSUFFICIENT_ACCESSIBLE_CAPACITY"
HOUSEHOLD_TOO_LARGE = "HOUSEHOLD_TOO_LARGE"
KEEP_APART_WITHIN_HOUSEHOLD = "KEEP_APART_WITHIN_HOUSEHOLD"
KEEP_APART_PINNED_TOGETHER = "KEEP_APART_PINNED_TOGETHER"
CONFLICTING_PINS = "CONFLICTING_PINS"
PIN_TO_INACTIVE_TABLE = "PIN_TO_INACTIVE_TABLE"
PIN_TO_INACCESSIBLE_TABLE = "PIN_TO_INACCESSIBLE_TABLE"
PINNED_OVER_CAPACITY = "PINNED_OVER_CAPACITY"
LOCK_ON_INACTIVE_TABLE = "LOCK_ON_INACTIVE_TABLE"
LOCK_OVER_CAPACITY = "LOCK_OVER_CAPACITY"
LOCK_ON_INACCESSIBLE_TABLE = "LOCK_ON_INACCESSIBLE_TABLE"
KEEP_APART_LOCKED_TOGETHER = "KEEP_APART_LOCKED_TOGETHER"
LOCK_SPLITS_HOUSEHOLD = "LOCK_SPLITS_HOUSEHOLD"
LOCK_CONFLICTS_WITH_PIN = "LOCK_CONFLICTS_WITH_PIN"


class _Groups:
    """Union-find over guest IDs."""

    def __init__(self, guest_ids: list[str]) -> None:
        self.parent = {g: g for g in guest_ids}

    def find(self, guest_id: str) -> str:
        root = guest_id
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[guest_id] != root:
            self.parent[guest_id], guest_id = root, self.parent[guest_id]
        return root

    def union(self, a: str, b: str) -> None:
        self.parent[self.find(a)] = self.find(b)


def _eligible(table: SolverTable, needs_accessible: bool) -> bool:
    return table.is_active and (table.is_accessible or not needs_accessible)


def precheck(problem: SolverInput) -> tuple[PrecheckFinding, ...]:
    findings: list[PrecheckFinding] = []
    guests = problem.guest_by_id
    tables = problem.table_by_id
    active = [t for t in problem.tables if t.is_active]

    # Total capacity (BR-HC-1 + BR-HC-2).
    if len(guests) > sum(t.capacity for t in active):
        findings.append(
            PrecheckFinding(INSUFFICIENT_CAPACITY, table_ids=tuple(t.id for t in active))
        )
    needing = [g.id for g in problem.guests if g.requires_accessible_seating]
    accessible = [t for t in active if t.is_accessible]
    if len(needing) > sum(t.capacity for t in accessible):
        findings.append(
            PrecheckFinding(
                INSUFFICIENT_ACCESSIBLE_CAPACITY,
                guest_ids=tuple(needing),
                table_ids=tuple(t.id for t in accessible),
            )
        )

    groups = _Groups(list(guests))
    for household in problem.households:
        for member in household.member_ids[1:]:
            groups.union(household.member_ids[0], member)
    members: dict[str, list[str]] = defaultdict(list)
    for guest_id in guests:
        members[groups.find(guest_id)].append(guest_id)
    households_of: dict[str, list[str]] = defaultdict(list)
    for household in problem.households:
        households_of[groups.find(household.member_ids[0])].append(household.id)

    # Keep-apart pair forced together by required grouping (BR-HC-3 vs BR-HC-4).
    for pair in problem.keep_apart:
        a, b = pair.guest_ids
        if groups.find(a) == groups.find(b):
            findings.append(
                PrecheckFinding(
                    KEEP_APART_WITHIN_HOUSEHOLD,
                    guest_ids=pair.guest_ids,
                    constraint_ids=(pair.id, *households_of[groups.find(a)]),
                )
            )

    # Group size against the largest table it could use (BR-HC-2/3/5).
    for root, group in members.items():
        if len(group) < 2:
            continue
        needs_accessible = any(guests[g].requires_accessible_seating for g in group)
        largest = max(
            (t.capacity for t in problem.tables if _eligible(t, needs_accessible)), default=0
        )
        if len(group) > largest:
            findings.append(
                PrecheckFinding(
                    HOUSEHOLD_TOO_LARGE,
                    guest_ids=tuple(group),
                    constraint_ids=tuple(households_of[root]),
                )
            )

    # Pins: each group may be pinned to one table only, and that table must be
    # usable by the whole group and hold every group pinned to it (BR-HC-6).
    pins_of: dict[str, list[tuple[str, str]]] = defaultdict(list)  # root -> (pin id, table id)
    for pin in problem.pins:
        pins_of[groups.find(pin.guest_id)].append((pin.id, pin.table_id))
    forced: dict[str, list[str]] = defaultdict(list)  # table id -> roots pinned to it
    for root, pinned in pins_of.items():
        pin_ids = tuple(pin_id for pin_id, _ in pinned)
        targets = sorted({table_id for _, table_id in pinned})
        if len(targets) > 1:
            findings.append(
                PrecheckFinding(
                    CONFLICTING_PINS,
                    guest_ids=tuple(members[root]),
                    table_ids=tuple(targets),
                    constraint_ids=pin_ids + tuple(households_of[root]),
                )
            )
            continue
        table = tables[targets[0]]
        forced[table.id].append(root)
        if not table.is_active:
            findings.append(
                PrecheckFinding(
                    PIN_TO_INACTIVE_TABLE,
                    guest_ids=tuple(members[root]),
                    table_ids=(table.id,),
                    constraint_ids=pin_ids,
                )
            )
        elif not table.is_accessible:
            needing_here = tuple(g for g in members[root] if guests[g].requires_accessible_seating)
            if needing_here:
                findings.append(
                    PrecheckFinding(
                        PIN_TO_INACCESSIBLE_TABLE,
                        guest_ids=needing_here,
                        table_ids=(table.id,),
                        constraint_ids=pin_ids,
                    )
                )
    # Keep-apart pair whose groups are pinned to the same table (BR-HC-4 vs BR-HC-6).
    pinned_table = {
        root: pinned[0][1]
        for root, pinned in pins_of.items()
        if len({table_id for _, table_id in pinned}) == 1
    }
    for pair in problem.keep_apart:
        root_a, root_b = (groups.find(g) for g in pair.guest_ids)
        table_id = pinned_table.get(root_a)
        if root_a != root_b and table_id is not None and table_id == pinned_table.get(root_b):
            findings.append(
                PrecheckFinding(
                    KEEP_APART_PINNED_TOGETHER,
                    guest_ids=pair.guest_ids,
                    table_ids=(table_id,),
                    constraint_ids=(
                        pair.id,
                        *(pin_id for root in (root_a, root_b) for pin_id, _ in pins_of[root]),
                    ),
                )
            )
    for table_id, roots in forced.items():
        table = tables[table_id]
        seated = [g for root in roots for g in members[root]]
        if table.is_active and len(seated) > table.capacity:
            findings.append(
                PrecheckFinding(
                    PINNED_OVER_CAPACITY,
                    guest_ids=tuple(seated),
                    table_ids=(table_id,),
                    constraint_ids=tuple(pin_id for root in roots for pin_id, _ in pins_of[root]),
                )
            )

    # Table locks (BR-HC-7, D28): a locked table holds exactly its guest set.
    lock_by_table = {lock.table_id: lock for lock in problem.locks}
    locked_at = {g: lock.table_id for lock in problem.locks for g in lock.guest_ids}
    for lock in problem.locks:
        table = tables[lock.table_id]
        keep = tuple(sorted(lock.guest_ids))
        if keep and not table.is_active:
            findings.append(PrecheckFinding(LOCK_ON_INACTIVE_TABLE, keep, (table.id,), (lock.id,)))
        elif len(keep) > table.capacity:
            findings.append(PrecheckFinding(LOCK_OVER_CAPACITY, keep, (table.id,), (lock.id,)))
        needing_access = tuple(g for g in keep if guests[g].requires_accessible_seating)
        if needing_access and not table.is_accessible:
            findings.append(
                PrecheckFinding(LOCK_ON_INACCESSIBLE_TABLE, needing_access, (table.id,), (lock.id,))
            )
        for pair in problem.keep_apart:
            if set(pair.guest_ids) <= set(keep):
                findings.append(
                    PrecheckFinding(
                        KEEP_APART_LOCKED_TOGETHER, pair.guest_ids, (table.id,), (lock.id, pair.id)
                    )
                )
    for root, group in members.items():
        locked = sorted({locked_at[g] for g in group if g in locked_at})
        lock_ids = tuple(lock_by_table[t].id for t in locked)
        if locked and (len(locked) > 1 or any(g not in locked_at for g in group)):
            # The group shares one table, but the lock(s) keep part of it at a
            # table that nobody else may join (or at two tables).
            findings.append(
                PrecheckFinding(
                    LOCK_SPLITS_HOUSEHOLD,
                    tuple(group),
                    tuple(locked),
                    lock_ids + tuple(households_of[root]),
                )
            )
            continue
        target = pinned_table.get(root)
        if target is None or locked == [target]:
            continue
        if locked or target in lock_by_table:
            # Pinned away from its lock, or pinned to a locked table it is not part of.
            tables_involved = tuple(sorted({target, *locked}))
            target_lock = (lock_by_table[target].id,) if target in lock_by_table else ()
            findings.append(
                PrecheckFinding(
                    LOCK_CONFLICTS_WITH_PIN,
                    tuple(group),
                    tables_involved,
                    tuple(dict.fromkeys(lock_ids + target_lock))
                    + tuple(pin_id for pin_id, _ in pins_of[root]),
                )
            )
    return tuple(findings)
