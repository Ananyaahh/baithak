"""Response models for the operational health endpoints."""

from typing import Literal

from pydantic import BaseModel, Field


class LivenessResponse(BaseModel):
    """The process is running and able to serve HTTP."""

    status: Literal["ok"] = Field(description="Always 'ok' when the process responds.")


class ReadinessResponse(BaseModel):
    """Whether the application can currently serve requests."""

    status: Literal["ready", "not_ready"]
    database: Literal["connected", "unavailable"]
