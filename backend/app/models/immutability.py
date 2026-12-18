"""ORM-level enforcement of immutable history (database design §10.1, D7, D8).

Insert-only tables can never be updated or deleted through a ``Session``.
An optimization run can be updated exactly once: from ``RUNNING`` to its
final state, changing only its outcome columns. Database triggers are
deferred (DQ-13); Core ``UPDATE``/``DELETE`` statements bypass this check, so
services must not issue them against these tables.
"""

from typing import Any

import sqlalchemy as sa
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.models.enums import RunStatus
from app.models.optimization import InputSnapshot, OptimizationRun, OptimizationRunBaseline
from app.models.plan import Assignment, PlanMetric, SeatingPlan
from app.models.publication import PlanPublication

INSERT_ONLY: tuple[type[Any], ...] = (
    InputSnapshot,
    OptimizationRunBaseline,
    SeatingPlan,
    Assignment,
    PlanMetric,
    PlanPublication,
)

RUN_OUTCOME_COLUMNS = frozenset(
    {
        "status",
        "solver_status",
        "failure_code",
        "best_objective",
        "best_bound",
        "wall_time_seconds",
        "diagnosis",
        "finished_at",
    }
)


class ImmutableRecordError(RuntimeError):
    """A programming error: code tried to change stored history."""


def _changed_columns(obj: Any) -> set[str]:
    state = sa.inspect(obj)
    return {
        attr.key
        for attr in state.mapper.column_attrs
        if state.attrs[attr.key].history.has_changes()
    }


def _original_status(obj: OptimizationRun) -> Any:
    history = sa.inspect(obj).attrs["status"].history
    return history.deleted[0] if history.deleted else obj.status


@event.listens_for(Session, "before_flush")
def _enforce_immutability(session: Session, _flush_context: Any, _instances: Any) -> None:
    for obj in session.deleted:
        if isinstance(obj, (*INSERT_ONLY, OptimizationRun)):
            raise ImmutableRecordError(f"{type(obj).__name__} records cannot be deleted.")
    for obj in session.dirty:
        if isinstance(obj, INSERT_ONLY) and _changed_columns(obj):
            raise ImmutableRecordError(f"{type(obj).__name__} records cannot be modified.")
        if isinstance(obj, OptimizationRun):
            changed = _changed_columns(obj)
            if not changed:
                continue
            if _original_status(obj) is not RunStatus.RUNNING:
                raise ImmutableRecordError("A finalized optimization run cannot be modified.")
            if not changed <= RUN_OUTCOME_COLUMNS:
                raise ImmutableRecordError(
                    "Only outcome columns of a running optimization run can change: "
                    + ", ".join(sorted(changed - RUN_OUTCOME_COLUMNS))
                )
