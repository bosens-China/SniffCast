"""Windows background daemon, Task Scheduler registration, and log tailing utilities."""

from backend.service.manager import ServiceManager
from backend.service.runtime import ServiceRuntimeInfo, get_active_service_runtime
from backend.service.scheduler import TASK_NAME, TaskScheduleStatus

__all__ = [
    "TASK_NAME",
    "ServiceManager",
    "ServiceRuntimeInfo",
    "TaskScheduleStatus",
    "get_active_service_runtime",
]
