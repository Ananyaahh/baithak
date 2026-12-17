"""Centralised logging configuration.

Modules obtain loggers with ``logging.getLogger(__name__)``. This module only
configures the root logger once per process; it never removes handlers that
someone else (uvicorn, pytest) installed.
"""

import logging

from app.core.config import LogLevel

LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"
_HANDLER_NAME = "baithak.console"


def configure_logging(level: LogLevel) -> None:
    """Set the root log level and install the Baithak console handler once."""
    root = logging.getLogger()
    root.setLevel(level.value)
    if any(handler.get_name() == _HANDLER_NAME for handler in root.handlers):
        return
    handler = logging.StreamHandler()
    handler.set_name(_HANDLER_NAME)
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    root.addHandler(handler)
