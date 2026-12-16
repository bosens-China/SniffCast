"""Pydantic models and constants for cross-platform host power control."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

PowerAction = Literal["shutdown", "hibernate"]
HostPlatform = Literal["windows", "macos", "linux", "unknown"]

MIN_DELAY_SECONDS = 5
MAX_DELAY_SECONDS = 8 * 3600
DEFAULT_DELAY_SECONDS = 30


class PowerActionCapability(BaseModel):
    action: PowerAction
    label: str
    description: str
    supported: bool = True
    reason: str = ""


class ScheduledPowerTask(BaseModel):
    action: PowerAction
    label: str
    delay_seconds: int
    scheduled_at: float
    execute_at: float


class PowerStatusResponse(BaseModel):
    platform: HostPlatform
    hostname: str
    in_container: bool = False
    actions: list[PowerActionCapability]
    pending: ScheduledPowerTask | None = None
    last_error: str = ""


class PowerScheduleRequest(BaseModel):
    action: PowerAction
    delay_seconds: int = Field(
        default=DEFAULT_DELAY_SECONDS,
        ge=MIN_DELAY_SECONDS,
        le=MAX_DELAY_SECONDS,
    )
