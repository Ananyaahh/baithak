"""Optimization-run execution: Tx 1, the solve, Tx 2 (database design §8.2; domain §6).

``execute_run`` is the one entry point that runs the CP-SAT solver for an
optimization request. It reuses the run lifecycle in
:mod:`app.services.optimization_runs` unchanged:

1. Hold a concurrent-solve slot for the whole request (BR-LIM-3; acquired
   before anything is written, released in ``finally``).
2. **Tx 1** ``start_run``: guard, snapshot, ``RUNNING`` run, baseline.
3. Read the run's own snapshot, recorded parameters and baseline plan in a
   short read transaction. All three are immutable, and the solve uses only
   them, never the mutable event inputs.
4. **Solve** with no transaction or connection held. The solver verifies its
   own plan (``ensure_valid``) and objective.
5. **Tx 2** ``record_run_results``: validates every plan again through the
   service validator, stores plans, assignments and metrics, and finalizes the
   run, all in one transaction.
6. If Tx 2 itself fails, it is rolled back as a whole, and the run is
   finalized as ``FAILED``/``INTERNAL_ERROR`` in a separate transaction. If
   even that fails, the run stays ``RUNNING`` and is later reported as
   abandoned (design §8.5).

Outcome mapping (domain BR-SOL-2, BR-SOL-5):

=====================================  =========  ===================
Solve outcome                          Run        solver_status / code
=====================================  =========  ===================
OPTIMAL / FEASIBLE                     SUCCEEDED  OPTIMAL / FEASIBLE
INFEASIBLE (precheck or CP-SAT)        SUCCEEDED  INFEASIBLE
UNKNOWN (time limit, no plan)          SUCCEEDED  UNKNOWN
MODEL_INVALID                          FAILED     MODEL_INVALID
Invalid plan (solver or Tx 2 check)    FAILED     VALIDATION_FAILED
Event archived during the solve        FAILED     EVENT_ARCHIVED
Any other error                        FAILED     INTERNAL_ERROR
=====================================  =========  ===================

Not supported yet, so rejected with 422 before anything is written instead of
silently ignored: stability modes other than ``SOFT`` (affected guests,
§8.3), more than one plan (alternatives, D32) and objective weights other
than ``preferred_zone``, ``companion`` and ``stability`` (warmth, D31).
No error text is ever stored on a run or returned to a client.
"""

import copy
import logging
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.exceptions import DomainValidationError
from app.models import InputSnapshot, OptimizationRun
from app.models.enums import FailureCode, RunMode, RunStatus, StabilityMode
from app.models.enums import SolverStatus as RunSolverStatus
from app.models.types import utcnow
from app.services.event_inputs import get_in_event
from app.services.events import EventRef, unit_of_work
from app.services.optimization_runs import (
    PlanCandidate,
    RunOutcome,
    RunRequest,
    baseline_plan_id,
    record_run_results,
    start_run,
)
from app.services.plans import plan_assignment_map
from app.services.solver_adapter import solver_input_from_snapshot
from app.services.solver_limits import SolverLimits, SolveSlots
from app.solver import (
    SOLVER_VERSION,
    ObjectiveBreakdown,
    ObjectiveTermKey,
    ObjectiveWeights,
    SolutionVerificationError,
    SolverParameters,
    SolverResult,
    SolverStatus,
    solve,
)
from app.solver.domain import MAX_RANDOM_SEED, SolverInputError

logger = logging.getLogger(__name__)

NOT_SUPPORTED = "not_supported"
INVALID_OBJECTIVE_WEIGHTS = "invalid_objective_weights"
WEIGHT_KEYS = tuple(key.value for key in ObjectiveTermKey)

#: Plan-metric catalogue (design §6.16, Proposed). Objective terms carry the
#: term's breakdown in ``details``; movement counts (domain §8.4) are stored
#: for replans only.
OBJECTIVE_METRIC_PREFIX = "objective."
MOVEMENT_METRICS = ("kept", "moved", "forced_moves", "newly_seated", "removed")

_PLAN_STATUSES = {SolverStatus.OPTIMAL, SolverStatus.FEASIBLE}
_RUN_SOLVER_STATUS = {
    SolverStatus.OPTIMAL: RunSolverStatus.OPTIMAL,
    SolverStatus.FEASIBLE: RunSolverStatus.FEASIBLE,
    SolverStatus.INFEASIBLE: RunSolverStatus.INFEASIBLE,
    SolverStatus.UNKNOWN: RunSolverStatus.UNKNOWN,
}


def _not_supported(option: str, message: str) -> DomainValidationError:
    return DomainValidationError(message, details={"reason": NOT_SUPPORTED, "option": option})


def objective_weights(values: Mapping[str, Any]) -> ObjectiveWeights:
    """The run's weights (BR-SP-7). Missing keys take the provisional defaults."""
    unknown = sorted(str(key) for key in values if key not in WEIGHT_KEYS)
    if unknown:
        raise DomainValidationError(
            "Unknown objective weights.",
            details={"reason": INVALID_OBJECTIVE_WEIGHTS, "keys": unknown},
        )
    try:
        return ObjectiveWeights(**dict(values))
    except SolverInputError as exc:
        raise DomainValidationError(
            "Objective weights must be integers between 0 and 1000000.",
            details={"reason": INVALID_OBJECTIVE_WEIGHTS},
        ) from exc


def _weights_record(weights: ObjectiveWeights) -> dict[str, int]:
    return {
        "preferred_zone": weights.preferred_zone,
        "companion": weights.companion,
        "stability": weights.stability,
    }


def _prepare(request: RunRequest) -> RunRequest:
    """Reject what the solver cannot honour; record what it will use."""
    if request.stability_mode not in (None, StabilityMode.SOFT):
        raise _not_supported(
            "stability_mode", "Only the SOFT stability mode can be solved at present."
        )
    if request.requested_alternatives != 1 or request.min_alternative_difference is not None:
        raise _not_supported(
            "requested_alternatives", "Alternative plans cannot be generated at present."
        )
    seed = request.random_seed
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= MAX_RANDOM_SEED:
        raise DomainValidationError(f"random_seed must be an integer in [0, {MAX_RANDOM_SEED}].")
    weights = objective_weights(request.objective_weights)
    # The run records exactly the weights and OR-Tools version the solve uses.
    return replace(
        request, objective_weights=_weights_record(weights), solver_version=SOLVER_VERSION
    )


@dataclass(frozen=True, slots=True)
class _SolveInput:
    snapshot: dict[str, Any]
    baseline: dict[str, str] | None
    parameters: SolverParameters
    weights: ObjectiveWeights


def _load_solve_input(session: Session, ref: EventRef, run_id: uuid.UUID) -> _SolveInput:
    """Read the run's immutable inputs, then end the transaction before solving."""
    with unit_of_work(session):
        run = get_in_event(session, OptimizationRun, ref, run_id)
        snapshot = session.get_one(InputSnapshot, run.input_snapshot_id)
        base_id = baseline_plan_id(session, run)
        if (run.mode is RunMode.REPLAN) != (base_id is not None):
            raise RuntimeError("The run's baseline is missing or unexpected.")
        return _SolveInput(
            # A private copy: nothing the solve does can reach the stored snapshot.
            snapshot=copy.deepcopy(snapshot.snapshot),
            baseline=plan_assignment_map(session, base_id) if base_id else None,
            parameters=SolverParameters(
                time_limit_seconds=run.time_limit_seconds,
                num_workers=run.num_workers,
                random_seed=run.random_seed,
            ),
            weights=objective_weights(run.objective_weights),
        )


def _metrics(
    breakdown: ObjectiveBreakdown, solve_input: _SolveInput
) -> tuple[dict[str, float], dict[str, dict[str, Any]]]:
    values: dict[str, float] = {}
    details: dict[str, dict[str, Any]] = {}
    for term in breakdown.terms:
        key = OBJECTIVE_METRIC_PREFIX + term.key.value
        values[key] = float(term.contribution)
        details[key] = term.as_dict()
    if solve_input.baseline is not None:
        stability = breakdown.term(ObjectiveTermKey.STABILITY)
        counts = dict(stability.details)
        excluded = set(solve_input.snapshot["excluded_guest_ids"])
        values |= {
            "kept": float(stability.satisfied),
            "moved": float(stability.unsatisfied),
            "forced_moves": float(counts["rule_forced_moves"]),
            "newly_seated": float(counts["newly_seated"]),
            "removed": float(sum(g in excluded for g in solve_input.baseline)),
        }
    return values, details


def outcome_from_result(result: SolverResult, solve_input: _SolveInput) -> RunOutcome:
    """Translate a solver result into the run outcome (mapping in the module doc)."""
    wall_time = result.metrics.wall_time_seconds
    if result.status is SolverStatus.MODEL_INVALID:
        return RunOutcome(failure_code=FailureCode.MODEL_INVALID, wall_time_seconds=wall_time)
    status = _RUN_SOLVER_STATUS[result.status]
    if result.status not in _PLAN_STATUSES:
        # INFEASIBLE / UNKNOWN: no plan. The diagnosis (BR-SOL-6) is not built yet.
        return RunOutcome(solver_status=status, wall_time_seconds=wall_time)
    breakdown = result.objective
    if breakdown is None:  # guarded by SolverResult's invariants
        raise RuntimeError("A solution without an objective breakdown.")
    values, details = _metrics(breakdown, solve_input)
    plan = PlanCandidate(
        solver_status=status,
        objective_value=float(breakdown.total),
        assignments={uuid.UUID(a.guest_id): uuid.UUID(a.table_id) for a in result.assignments},
        metrics=values,
        metric_details=details,
    )
    return RunOutcome(
        solver_status=status,
        plans=[plan],
        best_objective=result.objective_value,
        best_bound=result.best_bound,
        wall_time_seconds=wall_time,
    )


def _solve(session: Session, ref: EventRef, run_id: uuid.UUID) -> RunOutcome:
    """Everything between Tx 1 and Tx 2; never raises for a handled failure."""
    try:
        solve_input = _load_solve_input(session, ref, run_id)
        problem = solver_input_from_snapshot(
            solve_input.snapshot,
            lock_reference=solve_input.baseline,  # HC-7 (D28)
            baseline=solve_input.baseline,  # stability (BR-SP-4)
            weights=solve_input.weights,
        )
        return outcome_from_result(solve(problem, solve_input.parameters), solve_input)
    except SolutionVerificationError:
        logger.exception("Run %s: the solver produced an invalid plan.", run_id)
        return RunOutcome(failure_code=FailureCode.VALIDATION_FAILED)
    except Exception:
        logger.exception("Run %s: the solve failed.", run_id)
        return RunOutcome(failure_code=FailureCode.INTERNAL_ERROR)


def _fail_unfinished_run(session: Session, ref: EventRef, run_id: uuid.UUID) -> None:
    """Finalize a still-RUNNING run as INTERNAL_ERROR (conditional, at most once)."""
    with unit_of_work(session):
        session.execute(
            sa.update(OptimizationRun)
            .where(
                OptimizationRun.id == run_id,
                OptimizationRun.event_id == ref.event_id,
                OptimizationRun.status == RunStatus.RUNNING,
            )
            .values(
                status=RunStatus.FAILED,
                failure_code=FailureCode.INTERNAL_ERROR,
                finished_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )


def _reload(session: Session, ref: EventRef, run_id: uuid.UUID) -> OptimizationRun:
    with unit_of_work(session):
        run = get_in_event(session, OptimizationRun, ref, run_id)
        session.refresh(run)
        return run


def execute_run(
    session: Session,
    ref: EventRef,
    expected_revision: int,
    request: RunRequest,
    *,
    limits: SolverLimits,
    slots: SolveSlots,
) -> OptimizationRun:
    """Run one optimization request end to end and return the finalized run.

    Raises before anything is written: ``SolverBusyError`` (503) if no solve
    slot is free, and the 422/404/409 errors of request validation and Tx 1.
    Once the run exists, every handled failure finalizes it as ``FAILED`` and
    the run is returned; plans are never published here.
    """
    prepared = _prepare(request)
    with slots.slot():
        run = start_run(session, ref, expected_revision, prepared, limits=limits)
        run_id = run.id
        outcome = _solve(session, ref, run_id)
        try:
            return record_run_results(session, ref, run_id, outcome)
        except Exception:
            # unit_of_work has rolled Tx 2 back as a whole: no partial plan data.
            logger.exception("Run %s: storing the results failed.", run_id)
            _fail_unfinished_run(session, ref, run_id)
            return _reload(session, ref, run_id)
