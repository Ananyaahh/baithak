"""Optimization run integrity (database design §8; domain §6, §8).

No solver is called here. ``start_run`` performs Tx 1 (guard, snapshot, run,
baseline); ``record_run_results`` performs Tx 2 (lock, validate, store plans).
The solve between them happens outside any transaction
(``app.services.run_execution``).

Integrity rules enforced:

* A REPLAN run always has a baseline row, created in the same transaction as
  the run; the baseline is the current published plan, and replanning without
  one is rejected with 422 (D20).
* A solver plan's ``input_snapshot_id`` is always its run's snapshot; callers
  cannot supply another one.
* Plans are validated against that snapshot (with the baseline as the lock
  reference) before anything is stored; a violation fails the run
  (``VALIDATION_FAILED``) and stores no plans (BR-VAL-2).
* A run is finalized exactly once, from ``RUNNING``.
* If the event was archived during the solve, the run fails with
  ``EVENT_ARCHIVED`` and no plans are stored (OQ-25 proposed default).
"""

import math
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, DomainValidationError
from app.models import (
    Assignment,
    InputSnapshot,
    OptimizationRun,
    OptimizationRunBaseline,
    PlanMetric,
    SeatingPlan,
)
from app.models.enums import (
    FailureCode,
    PlanSource,
    RunMode,
    RunStatus,
    SolverStatus,
    StabilityMode,
)
from app.models.types import utcnow
from app.services.event_inputs import get_in_event
from app.services.events import EventRef, guard_event, lock_event_for_results, unit_of_work
from app.services.plan_validation import validate_plan
from app.services.plans import current_publication, next_version_number, plan_assignment_map
from app.services.snapshots import build_snapshot, require_included_guests, store_snapshot
from app.services.solver_limits import SolverLimits, check_event_size, limit_exceeded

PLAN_STATUSES = {SolverStatus.OPTIMAL, SolverStatus.FEASIBLE}


@dataclass(frozen=True)
class RunRequest:
    """Parameters of one optimization request.

    ``time_limit_seconds`` and ``num_workers`` default to the configured
    defaults when omitted; values above the configured maximums are rejected
    (BR-LIM-2), never capped.
    """

    mode: RunMode
    objective_weights: Mapping[str, Any]
    random_seed: int
    solver_version: str
    time_limit_seconds: float | None = None
    num_workers: int | None = None
    requested_alternatives: int = 1
    include_invited: bool = False
    stability_mode: StabilityMode | None = None
    max_moves: int | None = None
    min_alternative_difference: int | None = None


@dataclass(frozen=True)
class PlanCandidate:
    """One plan proposed by the solver, best first. Keys are guest/table IDs.

    ``metric_details`` optionally holds the JSON details of some ``metrics``
    keys (stored in ``plan_metrics.details``).
    """

    solver_status: SolverStatus
    objective_value: float
    assignments: Mapping[uuid.UUID, uuid.UUID]
    explanations: Mapping[uuid.UUID, Mapping[str, Any]] = field(default_factory=dict)
    metrics: Mapping[str, float] = field(default_factory=dict)
    metric_details: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)


@dataclass(frozen=True)
class RunOutcome:
    """The result of the solve: a solver status (with 0-3 plans) or a failure."""

    solver_status: SolverStatus | None = None
    plans: Sequence[PlanCandidate] = ()
    failure_code: FailureCode | None = None
    best_objective: float | None = None
    best_bound: float | None = None
    wall_time_seconds: float | None = None
    diagnosis: Mapping[str, Any] | None = None


def _effective_limits(request: RunRequest, limits: SolverLimits) -> tuple[float, int]:
    """The time limit and worker count to record and use (BR-LIM-2, D30)."""
    time_limit = (
        limits.default_time_limit_seconds
        if request.time_limit_seconds is None
        else request.time_limit_seconds
    )
    workers = limits.default_workers if request.num_workers is None else request.num_workers
    if (
        isinstance(time_limit, bool)
        or not isinstance(time_limit, int | float)
        or not math.isfinite(time_limit)
        or time_limit <= 0
    ):
        raise DomainValidationError("time_limit_seconds must be a positive number.")
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise DomainValidationError("num_workers must be a positive integer.")
    if time_limit > limits.max_time_limit_seconds:
        raise limit_exceeded(
            "solver_max_time_limit_seconds", limits.max_time_limit_seconds, time_limit
        )
    if workers > limits.max_workers:
        raise limit_exceeded("solver_max_workers", limits.max_workers, workers)
    return float(time_limit), workers


def _check_request(request: RunRequest) -> None:
    if not 1 <= request.requested_alternatives <= 3:
        raise DomainValidationError("requested_alternatives must be between 1 and 3.")
    if request.mode is RunMode.REPLAN:
        if request.stability_mode is None:
            raise DomainValidationError("A replanning run needs a stability mode.")
    elif request.stability_mode is not None or request.max_moves is not None:
        raise DomainValidationError("Stability options apply only to replanning runs.")
    if (request.stability_mode is StabilityMode.MAX_MOVES) != (request.max_moves is not None):
        raise DomainValidationError("max_moves is required for, and only for, MAX_MOVES.")
    if request.max_moves is not None and request.max_moves < 0:
        raise DomainValidationError("max_moves must not be negative.")


def start_run(
    session: Session,
    ref: EventRef,
    expected_revision: int,
    request: RunRequest,
    *,
    limits: SolverLimits,
) -> OptimizationRun:
    """Tx 1: record a RUNNING run with its snapshot (and baseline for REPLAN).

    Rejected with 422 before anything is written when the request exceeds a
    limit, the snapshot has no included guests (``no_included_guests``, D29) or
    the event exceeds an event-size limit (``limit_exceeded``).
    """
    _check_request(request)
    time_limit, workers = _effective_limits(request, limits)
    with unit_of_work(session):
        event = guard_event(session, ref, expected_revision)
        baseline_plan_id: uuid.UUID | None = None
        if request.mode is RunMode.REPLAN:
            publication = current_publication(session, event.id)
            if publication is None:
                raise DomainValidationError(
                    "Replanning needs a published plan as its baseline.",
                    details={"reason": "no_published_plan"},
                )
            baseline_plan_id = publication.plan_id

        data = build_snapshot(session, event, include_invited=request.include_invited)
        require_included_guests(data.content)
        check_event_size(data.content, data.ignored_items, limits)
        snapshot = store_snapshot(session, event, data)
        session.flush()
        run = OptimizationRun(
            event_id=event.id,
            input_snapshot_id=snapshot.id,
            mode=request.mode,
            requested_alternatives=request.requested_alternatives,
            min_alternative_difference=request.min_alternative_difference,
            stability_mode=request.stability_mode,
            max_moves=request.max_moves,
            objective_weights=dict(request.objective_weights),
            time_limit_seconds=time_limit,
            random_seed=request.random_seed,
            num_workers=workers,
            solver_version=request.solver_version,
            status=RunStatus.RUNNING,
        )
        session.add(run)
        session.flush()
        if baseline_plan_id is not None:
            session.add(
                OptimizationRunBaseline(
                    event_id=event.id, optimization_run_id=run.id, baseline_plan_id=baseline_plan_id
                )
            )
    return run


def baseline_plan_id(session: Session, run: OptimizationRun) -> uuid.UUID | None:
    return session.execute(
        sa.select(OptimizationRunBaseline.baseline_plan_id).where(
            OptimizationRunBaseline.optimization_run_id == run.id
        )
    ).scalar_one_or_none()


def _check_outcome(run: OptimizationRun, outcome: RunOutcome) -> None:
    """Programming errors in the caller (the future solver adapter) -> ValueError."""
    if outcome.failure_code is not None:
        if outcome.solver_status is not None or outcome.plans:
            raise ValueError("A failed run has no solver status and no plans.")
        return
    if outcome.solver_status is None:
        raise ValueError("A successful run needs a solver status.")
    if outcome.solver_status in PLAN_STATUSES:
        if not 1 <= len(outcome.plans) <= run.requested_alternatives:
            raise ValueError("OPTIMAL/FEASIBLE runs store 1..requested_alternatives plans.")
    elif outcome.plans:
        raise ValueError("INFEASIBLE/UNKNOWN runs store no plans.")
    if any(p.solver_status not in PLAN_STATUSES for p in outcome.plans):
        raise ValueError("Stored plans are OPTIMAL or FEASIBLE.")
    if any(not set(p.metric_details) <= set(p.metrics) for p in outcome.plans):
        raise ValueError("Metric details need a metric value.")


def _finalize(run: OptimizationRun, outcome: RunOutcome, *, finished_at: datetime) -> None:
    run.status = RunStatus.FAILED if outcome.failure_code else RunStatus.SUCCEEDED
    run.solver_status = outcome.solver_status
    run.failure_code = outcome.failure_code
    run.best_objective = outcome.best_objective
    run.best_bound = outcome.best_bound
    run.wall_time_seconds = outcome.wall_time_seconds
    run.diagnosis = dict(outcome.diagnosis) if outcome.diagnosis is not None else None
    run.finished_at = finished_at


def record_run_results(
    session: Session, ref: EventRef, run_id: uuid.UUID, outcome: RunOutcome
) -> OptimizationRun:
    """Tx 2: finalize the run and store its validated plans."""
    with unit_of_work(session):
        event_open = lock_event_for_results(session, ref)
        run = get_in_event(session, OptimizationRun, ref, run_id)
        if run.status is not RunStatus.RUNNING:
            raise ConflictError(
                "The run is already finalized.", details={"reason": "run_finalized"}
            )
        _check_outcome(run, outcome)
        now = utcnow()

        if not event_open:
            _finalize(run, RunOutcome(failure_code=FailureCode.EVENT_ARCHIVED), finished_at=now)
            return run

        snapshot = session.get_one(InputSnapshot, run.input_snapshot_id)
        base_id = baseline_plan_id(session, run)
        if (run.mode is RunMode.REPLAN) != (base_id is not None):
            raise ConflictError("The run's baseline is missing or unexpected.")
        lock_reference = plan_assignment_map(session, base_id) if base_id else None

        candidates = [
            {str(g): str(t) for g, t in plan.assignments.items()} for plan in outcome.plans
        ]
        if any(validate_plan(snapshot.snapshot, c, lock_reference) for c in candidates):
            _finalize(
                run,
                RunOutcome(
                    failure_code=FailureCode.VALIDATION_FAILED,
                    wall_time_seconds=outcome.wall_time_seconds,
                ),
                finished_at=now,
            )
            return run

        version = next_version_number(session, run.event_id)
        for rank, (plan, assignment_map) in enumerate(
            zip(outcome.plans, candidates, strict=True), 1
        ):
            seating_plan = SeatingPlan(
                event_id=run.event_id,
                source=PlanSource.SOLVER,
                input_snapshot_id=run.input_snapshot_id,  # never caller-supplied
                optimization_run_id=run.id,
                version_number=version + rank - 1,
                alternative_rank=rank,
                solver_status=plan.solver_status,
                objective_value=plan.objective_value,
            )
            session.add(seating_plan)
            session.flush()
            for guest_key, table_key in sorted(assignment_map.items()):
                explanation = dict(plan.explanations.get(uuid.UUID(guest_key), {}))
                session.add(
                    Assignment(
                        event_id=run.event_id,
                        plan_id=seating_plan.id,
                        guest_id=uuid.UUID(guest_key),
                        table_id=uuid.UUID(table_key),
                        explanation={**explanation, "placement": "SOLVER"},
                    )
                )
            for key, value in sorted(plan.metrics.items()):
                details = plan.metric_details.get(key)
                session.add(
                    PlanMetric(
                        event_id=run.event_id,
                        plan_id=seating_plan.id,
                        metric_key=key,
                        value=value,
                        details=dict(details) if details is not None else None,
                    )
                )
        _finalize(run, outcome, finished_at=now)
    return run
