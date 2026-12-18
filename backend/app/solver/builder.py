"""Construction of the CP-SAT feasibility model for a :class:`SolverInput`.

Decision variables: ``x[g, t] ∈ {0, 1}`` for every included guest ``g`` and
every table ``t``; ``x[g, t] = 1`` means guest ``g`` sits at table ``t``.

Each hard constraint is added by its own function, and every CP-SAT
constraint is named after the rule and the IDs involved (for later
infeasibility diagnosis). No objective is set: soft preferences are a later
stage, so any feasible plan is optimal.
"""

from dataclasses import dataclass

from ortools.sat.python import cp_model

from app.solver.domain import SolverInput

type VariableKey = tuple[str, str]  # (guest_id, table_id)


@dataclass(frozen=True, slots=True)
class BuiltModel:
    model: cp_model.CpModel
    x: dict[VariableKey, cp_model.IntVar]


def build_model(problem: SolverInput) -> BuiltModel:
    model = cp_model.CpModel()
    x = {
        (guest.id, table.id): model.new_bool_var(f"x[{guest.id},{table.id}]")
        for guest in problem.guests
        for table in problem.tables
    }
    built = BuiltModel(model=model, x=x)
    add_seated_exactly_once(built, problem)
    add_inactive_tables_unused(built, problem)
    add_capacity(built, problem)
    add_required_households(built, problem)
    add_keep_apart(built, problem)
    add_accessibility(built, problem)
    add_pins(built, problem)
    add_table_locks(built, problem)
    return built


def add_seated_exactly_once(built: BuiltModel, problem: SolverInput) -> None:
    """BR-HC-1: every included guest sits at exactly one table."""
    for guest in problem.guests:
        built.model.add_exactly_one(
            built.x[guest.id, table.id] for table in problem.tables
        ).with_name(f"HC-1 seated_once guest={guest.id}")


def add_inactive_tables_unused(built: BuiltModel, problem: SolverInput) -> None:
    """BR-HC-2: an inactive table has no usable capacity."""
    for table in problem.tables:
        if table.is_active:
            continue
        for guest in problem.guests:
            built.model.add(built.x[guest.id, table.id] == 0).with_name(
                f"HC-2 inactive_table table={table.id} guest={guest.id}"
            )


def add_capacity(built: BuiltModel, problem: SolverInput) -> None:
    """BR-HC-2: at most ``capacity`` guests per table (one seat per guest)."""
    for table in problem.tables:
        if not problem.guests:
            break
        built.model.add(
            sum(built.x[guest.id, table.id] for guest in problem.guests) <= table.capacity
        ).with_name(f"HC-2 capacity table={table.id}")


def add_required_households(built: BuiltModel, problem: SolverInput) -> None:
    """BR-HC-3: all included members of a required household share one table."""
    for household in problem.households:
        first, *others = household.member_ids
        for member in others:
            for table in problem.tables:
                built.model.add(built.x[member, table.id] == built.x[first, table.id]).with_name(
                    f"HC-3 household={household.id} guest={member} table={table.id}"
                )


def add_keep_apart(built: BuiltModel, problem: SolverInput) -> None:
    """BR-HC-4: the two guests never share a table."""
    for pair in problem.keep_apart:
        a, b = pair.guest_ids
        for table in problem.tables:
            built.model.add_at_most_one(built.x[a, table.id], built.x[b, table.id]).with_name(
                f"HC-4 keep_apart={pair.id} table={table.id}"
            )


def add_accessibility(built: BuiltModel, problem: SolverInput) -> None:
    """BR-HC-5: a guest needing accessible seating sits only at an accessible table."""
    for guest in problem.guests:
        if not guest.requires_accessible_seating:
            continue
        for table in problem.tables:
            if not table.is_accessible:
                built.model.add(built.x[guest.id, table.id] == 0).with_name(
                    f"HC-5 accessibility guest={guest.id} table={table.id}"
                )


def add_pins(built: BuiltModel, problem: SolverInput) -> None:
    """BR-HC-6: a pinned guest sits at the pinned table."""
    for pin in problem.pins:
        built.model.add(built.x[pin.guest_id, pin.table_id] == 1).with_name(f"HC-6 pin={pin.id}")


def add_table_locks(built: BuiltModel, problem: SolverInput) -> None:
    """BR-HC-7 (D28): a locked table holds exactly its lock's guest set."""
    for lock in problem.locks:
        keep = set(lock.guest_ids)
        for guest in problem.guests:
            value = 1 if guest.id in keep else 0
            built.model.add(built.x[guest.id, lock.table_id] == value).with_name(
                f"HC-7 lock={lock.id} guest={guest.id}"
            )
