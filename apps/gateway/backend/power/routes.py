"""FastAPI routes for cross-platform host power control (shutdown / hibernate)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend.core.http import check_request_origin
from backend.power.models import PowerScheduleRequest, PowerStatusResponse
from backend.power.service import host_power_service

router = APIRouter(
    prefix="/api/power",
    tags=["power"],
    dependencies=[Depends(check_request_origin)],
)


@router.get("/status", response_model=PowerStatusResponse)
async def get_power_status() -> PowerStatusResponse:
    return host_power_service.get_status()


@router.post("/schedule", response_model=PowerStatusResponse)
async def schedule_host_power(req: PowerScheduleRequest) -> PowerStatusResponse:
    try:
        return await host_power_service.schedule(req.action, req.delay_seconds)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/cancel", response_model=PowerStatusResponse)
async def cancel_host_power() -> PowerStatusResponse:
    return await host_power_service.cancel()
