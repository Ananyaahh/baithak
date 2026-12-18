"""Solver resource limits (BR-LIM, D26, D30) as plain service-layer values.

Services receive a :class:`SolverLimits` explicitly instead of reading global
settings, so they stay testable; the API layer builds it with
:meth:`SolverLimits.from_settings`.

:class:`SolveSlots` is the per-process concurrent-solve limit: a non-blocking
semaphore. The optimization request acquires a slot **before** writing the
run record and releases it in ``finally`` (database design §8.1). It is not
yet wired into a request path: running the solver from an optimization
request waits for the P3 objective (recorded weights must not be ignored).
"""

import math
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from app.core.config import Settings
from app.core.exceptions import DomainValidationError, SolverBusyError

LIMIT_EXCEEDED = "limit_exceeded"


@dataclass(frozen=True, slots=True)
class SolverLimits:
    default_time_limit_seconds: float
    max_time_limit_seconds: float
    default_workers: int
    max_workers: int
    max_concurrent_solves: int
    max_guests_per_event: int
    max_tables_per_event: int
    max_table_capacity: int
    max_preferences_per_event: int
    max_constraints_per_event: int

    @classmethod
    def from_settings(cls, settings: Settings) -> "SolverLimits":
        return cls(
            default_time_limit_seconds=settings.solver_default_time_limit_seconds,
            max_time_limit_seconds=settings.solver_max_time_limit_seconds,
            default_workers=settings.solver_default_workers,
            max_workers=settings.solver_max_workers,
            max_concurrent_solves=settings.solver_max_concurrent_solves,
            max_guests_per_event=settings.max_guests_per_event,
            max_tables_per_event=settings.max_tables_per_event,
            max_table_capacity=settings.max_table_capacity,
            max_preferences_per_event=settings.max_preferences_per_event,
            max_constraints_per_event=settings.max_constraints_per_event,
        )

    @property
    def retry_after_seconds(self) -> int:
        """Suggested wait when all slots are busy: one default-length solve."""
        return max(1, math.ceil(self.default_time_limit_seconds))


def limit_exceeded(limit: str, maximum: float, actual: float) -> DomainValidationError:
    """The 422 for any value above a configured maximum (never capped)."""
    return DomainValidationError(
        f"The request exceeds the configured limit {limit}.",
        details={"reason": LIMIT_EXCEEDED, "limit": limit, "maximum": maximum, "actual": actual},
    )


def check_event_size(
    content: dict[str, Any], ignored_items: list[dict[str, Any]], limits: SolverLimits
) -> None:
    """BR-LIM-4: compare a snapshot with the event-size limits.

    Counts include excluded guests and ignored items: the limits describe the
    event, not one run's view of it.
    """
    ignored = [item["item_type"] for item in ignored_items]
    counts = (
        (
            "max_guests_per_event",
            limits.max_guests_per_event,
            len(content["guests"]) + len(content["excluded_guest_ids"]),
        ),
        ("max_tables_per_event", limits.max_tables_per_event, len(content["tables"])),
        (
            "max_table_capacity",
            limits.max_table_capacity,
            max((t["capacity"] for t in content["tables"]), default=0),
        ),
        (
            "max_preferences_per_event",
            limits.max_preferences_per_event,
            len(content["preferred_zones"])
            + len(content["companions"])
            + len(content["warmth"])
            + ignored.count("GUEST_PREFERENCE"),
        ),
        (
            "max_constraints_per_event",
            limits.max_constraints_per_event,
            len(content["keep_apart"])
            + len(content["pins"])
            + len(content["locks"])
            + ignored.count("SEATING_CONSTRAINT"),
        ),
    )
    for limit, maximum, actual in counts:
        if actual > maximum:
            raise limit_exceeded(limit, maximum, actual)


class SolveSlots:
    """A per-process, non-blocking limit on simultaneous solves (BR-LIM-3)."""

    def __init__(self, limits: SolverLimits) -> None:
        self._semaphore = threading.BoundedSemaphore(limits.max_concurrent_solves)
        self._retry_after_seconds = limits.retry_after_seconds

    @contextmanager
    def slot(self) -> Iterator[None]:
        """Hold one slot for the body; raise SolverBusyError at once if none is free."""
        if not self._semaphore.acquire(blocking=False):
            raise SolverBusyError(retry_after_seconds=self._retry_after_seconds)
        try:
            yield
        finally:
            self._semaphore.release()
