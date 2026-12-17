import logging
from collections.abc import Iterator

import pytest

from app.core.config import LogLevel
from app.core.logging import configure_logging


@pytest.fixture
def root_logger() -> Iterator[logging.Logger]:
    root = logging.getLogger()
    original_level, original_handlers = root.level, list(root.handlers)
    yield root
    root.setLevel(original_level)
    root.handlers[:] = original_handlers


def _baithak_handlers(root: logging.Logger) -> list[logging.Handler]:
    return [h for h in root.handlers if h.get_name() == "baithak.console"]


def test_sets_root_level(root_logger: logging.Logger) -> None:
    configure_logging(LogLevel.WARNING)
    assert root_logger.level == logging.WARNING

    configure_logging(LogLevel.DEBUG)
    assert root_logger.level == logging.DEBUG


def test_installs_handler_once(root_logger: logging.Logger) -> None:
    root_logger.handlers[:] = [
        h for h in root_logger.handlers if h not in _baithak_handlers(root_logger)
    ]

    configure_logging(LogLevel.INFO)
    configure_logging(LogLevel.INFO)

    assert len(_baithak_handlers(root_logger)) == 1


def test_preserves_existing_handlers(root_logger: logging.Logger) -> None:
    existing = logging.NullHandler()
    root_logger.addHandler(existing)

    configure_logging(LogLevel.INFO)

    assert existing in root_logger.handlers
