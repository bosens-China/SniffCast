"""Host power control (cross-platform shutdown & hibernate/sleep with cancellable countdown)."""

from backend.power.models import (
    PowerAction,
    PowerActionCapability,
    PowerScheduleRequest,
    PowerStatusResponse,
    ScheduledPowerTask,
)
from backend.power.service import HostPowerService, host_power_service

__all__ = [
    "HostPowerService",
    "PowerAction",
    "PowerActionCapability",
    "PowerScheduleRequest",
    "PowerStatusResponse",
    "ScheduledPowerTask",
    "host_power_service",
]
