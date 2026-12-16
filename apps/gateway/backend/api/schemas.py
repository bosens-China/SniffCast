"""Pydantic request schemas for SniffCast Gateway API routes."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class DeviceSelectRequest(BaseModel):
    target: str = Field(..., description="Device location URL or UDN")


class DeviceControlRequest(BaseModel):
    device_target: str | None = Field(default=None)


class CastUrlRequest(BaseModel):
    url: str = Field(..., min_length=4)
    title: str = Field(default="")
    mime_type: str | None = Field(default=None)
    subtitle_url: str | None = Field(default=None)
    poster_url: str | None = Field(default=None)
    source_type: str = Field(default="direct")
    start_position: float = Field(default=0.0, ge=0.0)
    device_target: str | None = Field(default=None)


class CastTestRequest(BaseModel):
    mode: Literal["mp4", "mp4_ext_srt", "mkv_softsub"] = Field(default="mp4")
    device_target: str | None = Field(default=None)


class SeekRequest(BaseModel):
    seconds: float = Field(..., ge=0.0)
    device_target: str | None = Field(default=None)


class SeekRelativeRequest(BaseModel):
    delta: float
    device_target: str | None = Field(default=None)


class VolumeRequest(BaseModel):
    volume: int = Field(..., ge=0, le=100)
    device_target: str | None = Field(default=None)


class MuteRequest(BaseModel):
    muted: bool
    device_target: str | None = Field(default=None)


class ConfigPatchRequest(BaseModel):
    lan_ip: str | None = None
    proxy_url: str | None = None
    torrserver_cache_mb: int | None = Field(default=None, ge=64, le=8192)
    ssdp_timeout: int | None = Field(default=None, ge=2, le=15)
    catalog_4kvm_url: str | None = None
    catalog_cilixiong_url: str | None = None
