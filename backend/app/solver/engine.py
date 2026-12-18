"""CP-SAT execution: precheck, build, solve, extract, verify.

``solve`` is the single entry point used by services. It never touches a
database and holds no state between calls, so it can run in a worker thread
or process without a transaction open (database design §11).
"""

import logging
import time

from ortools.sat.python import cp_model

from app.core.exceptions import SolverInternalError
from app.solver.builder import BuiltModel, build_model
from app.solver.domain import (
    SolverAssignment,
    SolverInput,
    SolverMetrics,
    SolverParameters,
    SolverResult,
    SolverStatus,
)
from app.solver.precheck import precheck
from app.solver.verifier import ensure_valid

logger = logging.getLogger(__name__)


def solve(problem: SolverInput, parameters: SolverParameters) -> SolverResult:
    """Solve one seating problem.

    Returns a result for every solver outcome (including INFEASIBLE, UNKNOWN
    and MODEL_INVALID). Raises :class:`SolverInternalError` only for defects,
    such as a returned solution that fails independent verification.
    """
    started = time.perf_counter()
    findings = precheck(problem)
    if findings:
        return SolverResult(
            status=SolverStatus.INFEASIBLE,
            metrics=SolverMetrics(wall_time_seconds=time.perf_counter() - started),
            precheck_findings=findings,
        )
    return run_model(build_model(problem), problem, parameters, started=started)


def _configured_solver(parameters: SolverParameters) -> cp_model.CpSolver:
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(parameters.time_limit_seconds)
    solver.parameters.num_workers = parameters.num_workers
    solver.parameters.random_seed = parameters.random_seed
    solver.parameters.log_search_progress = False
    return solver


def run_model(
    built: BuiltModel,
    problem: SolverInput,
    parameters: SolverParameters,
    *,
    started: float | None = None,
) -> SolverResult:
    """Run CP-SAT on a built model and turn the outcome into a verified result."""
    started = time.perf_counter() if started is None else started
    solver = _configured_solver(parameters)
    raw_status = solver.solve(built.model)
    try:
        # SolverStatus values are CP-SAT's status names.
        status = SolverStatus(solver.status_name(raw_status))
    except ValueError:  # pragma: no cover - CP-SAT has no other statuses
        raise SolverInternalError("The solver returned an unrecognised status.") from None

    metrics = SolverMetrics(
        wall_time_seconds=time.perf_counter() - started,
        num_conflicts=solver.num_conflicts,
        num_branches=solver.num_branches,
        deterministic_time=solver.deterministic_time,
    )
    if status is SolverStatus.MODEL_INVALID:
        # A Baithak defect (BR-SOL-5). The detail goes to the log only.
        logger.error("CP-SAT rejected the model: %s", built.model.validate())
        return SolverResult(status=status, metrics=metrics)
    if status not in (SolverStatus.OPTIMAL, SolverStatus.FEASIBLE):
        return SolverResult(status=status, metrics=metrics)

    assignments = tuple(
        SolverAssignment(guest_id, table_id)
        for (guest_id, table_id), variable in built.x.items()
        if solver.boolean_value(variable)
    )
    ensure_valid(problem, assignments)
    return SolverResult(
        status=status,
        metrics=metrics,
        assignments=assignments,
        objective_value=solver.objective_value,
        best_bound=solver.best_objective_bound,
    )
