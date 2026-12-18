"""SolverLimits and the per-process concurrent-solve limit (BR-LIM-3, D30)."""

import dataclasses
import threading

import pytest

from app.core.config import Settings
from app.core.exceptions import SolverBusyError
from app.main import create_app
from app.services.solver_limits import SolverLimits, SolveSlots

LIMITS = SolverLimits.from_settings(Settings(_env_file=None))


def test_limits_mirror_settings() -> None:
    assert LIMITS.max_concurrent_solves == 2
    assert LIMITS.default_workers == 1
    assert LIMITS.retry_after_seconds == 10


def test_retry_after_rounds_up_and_is_at_least_one_second() -> None:
    assert dataclasses.replace(LIMITS, default_time_limit_seconds=2.1).retry_after_seconds == 3
    assert dataclasses.replace(LIMITS, default_time_limit_seconds=0.2).retry_after_seconds == 1


def test_saturation_is_rejected_immediately() -> None:
    slots = SolveSlots(LIMITS)

    with slots.slot(), slots.slot():
        with pytest.raises(SolverBusyError) as excinfo, slots.slot():
            pytest.fail("a third slot must not be granted")  # pragma: no cover
        assert excinfo.value.retry_after_seconds == 10
        assert excinfo.value.details == {"retry_after_seconds": 10}


def test_slot_is_released_after_success() -> None:
    slots = SolveSlots(dataclasses.replace(LIMITS, max_concurrent_solves=1))

    for _ in range(3):
        with slots.slot():
            pass


def test_slot_is_released_after_failure() -> None:
    slots = SolveSlots(dataclasses.replace(LIMITS, max_concurrent_solves=1))

    for _ in range(3):
        with pytest.raises(RuntimeError), slots.slot():
            raise RuntimeError("the solve failed")
    with slots.slot():
        pass


def test_rejection_does_not_consume_a_slot() -> None:
    slots = SolveSlots(dataclasses.replace(LIMITS, max_concurrent_solves=1))

    with slots.slot():
        for _ in range(5):
            with pytest.raises(SolverBusyError), slots.slot():
                pass  # pragma: no cover
    with slots.slot():
        pass


def test_limit_holds_across_threads() -> None:
    slots = SolveSlots(LIMITS)
    holding = threading.Barrier(3)
    release = threading.Event()
    errors: list[BaseException] = []

    def hold() -> None:
        try:
            with slots.slot():
                holding.wait(timeout=5)
                release.wait(timeout=5)
        except BaseException as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=hold) for _ in range(2)]
    for thread in threads:
        thread.start()
    holding.wait(timeout=5)  # both workers now hold a slot
    try:
        with pytest.raises(SolverBusyError), slots.slot():
            pass  # pragma: no cover
    finally:
        release.set()
        for thread in threads:
            thread.join(timeout=5)
    assert errors == []
    with slots.slot():  # both released
        pass


def test_app_has_one_slot_pool_per_process() -> None:
    settings = Settings(_env_file=None, solver_max_concurrent_solves=1)
    app = create_app(settings)

    slots = app.state.solve_slots
    with slots.slot(), pytest.raises(SolverBusyError), slots.slot():
        pass  # pragma: no cover
