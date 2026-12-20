"""The soft objective (domain BR-SP-1, BR-SP-2, BR-SP-4; docs/solver-objective.md).

Maximise   Σ w_zone · [guest g sits in their preferred zone]
         + Σ w_comp · [guest pair {a, b} with a companion wish sits together]
         - Σ w_stab · [guest g left a baseline table they could have kept]

All coefficients are non-negative integers (:class:`ObjectiveWeights`). The
objective never touches the hard constraints: it only ranks plans that already
satisfy HC-1..HC-7.

Two independent implementations live here:

* :func:`add_objective` states the objective in CP-SAT;
* :func:`evaluate_objective` recomputes it from a finished assignment in plain
  Python and returns the structured :class:`ObjectiveBreakdown`.

The engine checks that both agree on every solution.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from ortools.sat.python import cp_model

from app.core.exceptions import SolverInternalError
from app.solver.builder import BuiltModel
from app.solver.domain import (
    ObjectiveBreakdown,
    ObjectiveDirection,
    ObjectiveTerm,
    ObjectiveTermKey,
    SolverAssignment,
    SolverInput,
)

type GuestPair = tuple[str, str]  # sorted (guest_id, guest_id)


class ObjectiveVerificationError(SolverInternalError):
    """CP-SAT's objective value disagrees with the independent evaluation."""


@dataclass(frozen=True, slots=True)
class _Stability:
    eligible: dict[str, str]  # guest -> baseline table the guest can keep
    forced: tuple[str, ...]  # baseline guests one rule alone moves away
    newly_seated: tuple[str, ...]  # included guests without a baseline seat


def companion_pairs(problem: SolverInput) -> dict[GuestPair, list[str]]:
    """Unordered guest pairs with at least one companion wish, and the wishes' IDs.

    A mutual wish (two directional preferences, BR-SP-2) is one pair: it is
    rewarded once, so symmetric relationships are not double-counted.
    """
    pairs: dict[GuestPair, list[str]] = defaultdict(list)
    for preference in problem.companion_preferences:
        a, b = sorted((preference.guest_id, preference.companion_guest_id))
        pairs[(a, b)].append(preference.id)
    return {pair: sorted(ids) for pair, ids in sorted(pairs.items())}


def _stability(problem: SolverInput) -> _Stability:
    """Split the baseline into keepable seats and rule-forced moves (domain §8.4).

    A move is *rule-forced* when one hard constraint, applied to that guest
    alone, forbids the baseline table: it is inactive, the guest now needs an
    accessible table it lacks, the guest is pinned elsewhere, or a lock keeps
    the guest away from it. Rule-forced moves are not penalised.

    Moves that only a combination of constraints makes necessary (a shrunken
    table, a newly required household split across tables, a keep-apart
    partner pinned to the guest's table, ...) are *not* detected here: the
    guests involved stay keepable and such moves are penalised. This does not
    change which plan is optimal, because every valid plan pays for the
    necessary moves alike, but the stability contribution of a plan can be
    negative even when it makes no avoidable move. Such moves often cannot be
    attributed to one guest (any one of several may move).
    """
    guests = problem.guest_by_id
    tables = problem.table_by_id
    pinned = {pin.guest_id: pin.table_id for pin in problem.pins}
    locked_at = {g: lock.table_id for lock in problem.locks for g in lock.guest_ids}
    lock_sets = {lock.table_id: set(lock.guest_ids) for lock in problem.locks}
    eligible: dict[str, str] = {}
    forced: list[str] = []
    for seat in sorted(problem.baseline, key=lambda s: s.guest_id):
        table = tables[seat.table_id]
        guest = guests[seat.guest_id]
        blocked = (
            not table.is_active
            or (guest.requires_accessible_seating and not table.is_accessible)
            or pinned.get(guest.id, table.id) != table.id
            or locked_at.get(guest.id, table.id) != table.id
            or (table.id in lock_sets and guest.id not in lock_sets[table.id])
        )
        if blocked:
            forced.append(guest.id)
        else:
            eligible[guest.id] = table.id
    newly = tuple(sorted(set(guests) - {seat.guest_id for seat in problem.baseline}))
    return _Stability(eligible=eligible, forced=tuple(forced), newly_seated=newly)


def add_objective(built: BuiltModel, problem: SolverInput) -> bool:
    """Add the objective to the model. Returns False if it would be constant.

    Every term is stated exactly (no one-sided relaxations), so CP-SAT's
    objective value equals :func:`evaluate_objective` on any solution,
    including non-optimal FEASIBLE ones.
    """
    weights = problem.weights
    model = built.model
    terms: list[cp_model.LinearExprT] = []

    w_zone = weights.preferred_zone
    if w_zone:
        for preference in sorted(problem.zone_preferences, key=lambda p: p.id):
            in_zone = [
                built.x[preference.guest_id, t.id]
                for t in problem.tables
                if t.zone_id == preference.zone_id
            ]
            terms.extend(w_zone * variable for variable in in_zone)

    w_comp = weights.companion
    if w_comp:
        for a, b in companion_pairs(problem):
            together = model.new_bool_var(f"together[{a},{b}]")
            for table in problem.tables:
                xa, xb = built.x[a, table.id], built.x[b, table.id]
                # together == OR_t (xa ∧ xb), exactly: each guest sits at one table.
                model.add(together + xa - xb <= 1)
                model.add(together >= xa + xb - 1)
            terms.append(w_comp * together)

    w_stab = weights.stability
    if w_stab:
        for guest_id, table_id in _stability(problem).eligible.items():
            terms.append(-w_stab * (1 - built.x[guest_id, table_id]))

    if not terms:
        return False
    model.maximize(sum(terms))
    return True


def evaluate_objective(
    problem: SolverInput, assignments: Iterable[SolverAssignment]
) -> ObjectiveBreakdown:
    """The objective of a (valid) plan, term by term, in plain Python."""
    seat = {a.guest_id: a.table_id for a in assignments}
    zone_of = {t.id: t.zone_id for t in problem.tables}
    weights = problem.weights

    zone_hit: list[str] = []
    zone_miss: list[str] = []
    for preference in sorted(problem.zone_preferences, key=lambda p: p.id):
        table_id = seat.get(preference.guest_id)
        satisfied = table_id is not None and zone_of.get(table_id) == preference.zone_id
        (zone_hit if satisfied else zone_miss).append(preference.id)
    zone_term = ObjectiveTerm(
        key=ObjectiveTermKey.PREFERRED_ZONE,
        direction=ObjectiveDirection.REWARD,
        weight=weights.preferred_zone,
        unit="preference",
        evaluated=len(zone_hit) + len(zone_miss),
        satisfied=len(zone_hit),
        contribution=weights.preferred_zone * len(zone_hit),
        item_type="zone_preference",
        satisfied_ids=tuple(zone_hit),
        unsatisfied_ids=tuple(zone_miss),
    )

    pairs = companion_pairs(problem)
    pairs_together = 0
    wish_hit: list[str] = []
    wish_miss: list[str] = []
    for (a, b), preference_ids in pairs.items():
        together = a in seat and seat.get(a) == seat.get(b)
        pairs_together += together
        (wish_hit if together else wish_miss).extend(preference_ids)
    companion_term = ObjectiveTerm(
        key=ObjectiveTermKey.COMPANION,
        direction=ObjectiveDirection.REWARD,
        weight=weights.companion,
        unit="guest_pair",
        evaluated=len(pairs),
        satisfied=pairs_together,
        contribution=weights.companion * pairs_together,
        item_type="companion_preference",
        satisfied_ids=tuple(sorted(wish_hit)),
        unsatisfied_ids=tuple(sorted(wish_miss)),
        details=(
            ("mutual_pairs", sum(len(ids) > 1 for ids in pairs.values())),
            ("preferences", len(problem.companion_preferences)),
            ("preferences_satisfied", len(wish_hit)),
        ),
    )

    stability = _stability(problem)
    kept = sorted(g for g, t in stability.eligible.items() if seat.get(g) == t)
    moved = sorted(g for g, t in stability.eligible.items() if seat.get(g) != t)
    stability_term = ObjectiveTerm(
        key=ObjectiveTermKey.STABILITY,
        direction=ObjectiveDirection.PENALTY,
        weight=weights.stability,
        unit="guest",
        evaluated=len(stability.eligible),
        satisfied=len(kept),
        contribution=-weights.stability * len(moved),
        item_type="guest",
        satisfied_ids=tuple(kept),
        unsatisfied_ids=tuple(moved),
        details=(
            ("baseline_guests", len(problem.baseline)),
            ("newly_seated", len(stability.newly_seated)),
            ("rule_forced_moves", len(stability.forced)),
        ),
    )
    return ObjectiveBreakdown((zone_term, companion_term, stability_term))


def check_objective_value(breakdown: ObjectiveBreakdown, cp_sat_value: float) -> None:
    """Raise if CP-SAT's objective value is not the independently evaluated one."""
    if round(cp_sat_value) != breakdown.total or abs(cp_sat_value - breakdown.total) > 1e-6:
        raise ObjectiveVerificationError(
            "The solver's objective value does not match the plan.",
            details={"solver_value": cp_sat_value, "evaluated_value": breakdown.total},
        )
