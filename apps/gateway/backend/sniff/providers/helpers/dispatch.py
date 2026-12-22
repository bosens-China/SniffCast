"""YouTube job inspection, direct-media probing, and captured-media cast dispatch helpers."""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from typing import Any
from urllib.parse import urlparse

from backend.core.http import HLS_MIME_TYPE
from backend.dlna.controller import DLNAController
from backend.proxy.manager import ProxyManager
from backend.sniff.models import (
    YOUTUBE_AUTH_HINT,
    PrivateMediaRecord,
    SniffJobRecord,
    is_youtube_auth_error,
    validate_public_http_url_async,
)
from backend.sniff.providers.helpers.hls import infer_resolution_from_url
from backend.sniff.providers.helpers.media import detect_media_format
from backend.youtube.extract import extractor as yt_extractor
from backend.youtube.extract.formats import extract_youtube_video_id
from backend.youtube.models import _format_youtube_error

logger = logging.getLogger("sniffcast.sniff")


def parse_height(resolution: str | None) -> int | None:
    if not resolution or "x" not in resolution.lower():
        return None
    try:
        return int(resolution.lower().split("x", 1)[1])
    except ValueError:
        return None


def media_title_from_url(url: str) -> str:
    segment = url.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
    return segment or "在线视频"


async def populate_youtube_job(job: SniffJobRecord, *, cookies_txt: str | None) -> None:
    pre_vid = extract_youtube_video_id(job.url)
    try:
        if pre_vid:
            info, segments = await asyncio.gather(
                yt_extractor.extract_video_info(job.url, quality="4k", cookies_txt=cookies_txt),
                yt_extractor.fetch_sponsorblock_segments(pre_vid),
            )
        else:
            info = await yt_extractor.extract_video_info(job.url, quality="4k", cookies_txt=cookies_txt)
            segments = await yt_extractor.fetch_sponsorblock_segments(info.video_id) if info.video_id else []
        yt_data = info.to_dict()
        yt_data["sponsorblock_segments"] = [s.to_dict() for s in segments]
        job.youtube = yt_data
        job.page_title = info.title
        job.status = "completed"
        job.stage = "YouTube 视频信息解析完成"
    except Exception as exc:
        if is_youtube_auth_error(exc):
            job.status = "auth_required"
            job.auth_suspected = True
            job.auth_hint = YOUTUBE_AUTH_HINT
            job.error = _format_youtube_error(exc)
            job.stage = "该视频可能需要登录账号"
        else:
            job.status = "failed"
            job.error = _format_youtube_error(exc)
            job.stage = "YouTube 视频解析失败"


async def populate_direct_media_job(job: SniffJobRecord, *, proxy_mgr: ProxyManager) -> None:
    fmt = detect_media_format(job.url) or "other"
    media_id = f"direct_{secrets.token_hex(4)}"
    title = media_title_from_url(job.url)
    duration_sec: int | None = None
    resolution: str | None = infer_resolution_from_url(job.url)
    variants: list[dict[str, Any]] | None = None
    blob_hint: str | None = None
    manifest_text: str | None = None
    has_anti_leech = False

    if fmt == "hls":
        try:
            info = await proxy_mgr.inspect_hls(job.url, timeout=8.0)
            raw_manifest = info.get("manifest_text")
            if isinstance(raw_manifest, str) and raw_manifest.strip():
                manifest_text = raw_manifest
            dur = float(info.get("duration") or 0.0)
            if dur > 0:
                duration_sec = round(dur)
            raw_variants = info.get("variants") or []
            if raw_variants:
                variants = [
                    {
                        "url": str(v.get("uri") or ""),
                        "resolution": v.get("resolution"),
                        "height": parse_height(v.get("resolution")),
                        "bandwidth": v.get("bandwidth"),
                    }
                    for v in raw_variants
                    if v.get("uri")
                ]
                if variants and variants[0].get("resolution"):
                    resolution = variants[0]["resolution"]
            if info.get("encrypted"):
                has_anti_leech = True
                blob_hint = "HLS 加密流 (AES-128) · 需本地代理转发"
            elif info.get("is_live"):
                blob_hint = "HLS 实时直播流"
            elif variants:
                blob_hint = f"HLS 主列表 · {len(variants)} 档画质"
        except Exception as exc:
            logger.debug("Direct HLS inspect fallback for %s: %s", job.url, exc)

    media_item: dict[str, Any] = {
        "id": media_id,
        "url": job.url,
        "title": title,
        "format": fmt,
        "sourceKind": "direct",
        "mimeType": HLS_MIME_TYPE if fmt == "hls" else None,
        "sizeBytes": None,
        "durationSec": duration_sec,
        "resolution": resolution,
        "variants": variants,
        "hasAntiLeech": has_anti_leech,
        "headers": {},
        "isBlobBacked": False,
        "blobHint": blob_hint,
        "fingerprint": None,
        "manifestText": manifest_text,
        "pageUrl": job.url,
        "tabId": 0,
        "detectedAt": int(time.time() * 1000),
    }
    job.page_title = title
    job.media = [media_item]
    job.private_media[media_id] = PrivateMediaRecord(
        media_id=media_id,
        url=job.url,
        manifest_text=manifest_text,
    )
    job.status = "completed"
    job.stage = "已识别直链媒体资源"


async def cast_job_media(
    job: SniffJobRecord,
    *,
    media_id: str,
    variant_url: str | None,
    title: str,
    poster_url: str | None = None,
    start_position: float = 0.0,
    device_target: str | None = None,
    allow_local_urls: bool,
    proxy_mgr: ProxyManager,
    dlna: DLNAController,
) -> dict[str, Any]:
    media = next((m for m in job.media if m.get("id") == media_id), None)
    if media is None:
        raise KeyError("未找到对应的媒体资源")

    priv = job.private_media.get(media_id)
    priv_headers: dict[str, str] = dict(priv.headers) if priv else {}
    pub_headers = media.get("headers") or {}
    if "Referer" not in priv_headers and pub_headers.get("referer"):
        priv_headers["Referer"] = str(pub_headers["referer"])
    if "Origin" not in priv_headers and pub_headers.get("origin"):
        priv_headers["Origin"] = str(pub_headers["origin"])
    if "User-Agent" not in priv_headers and pub_headers.get("userAgent"):
        priv_headers["User-Agent"] = str(pub_headers["userAgent"])

    target_url = str(media["url"])
    manifest_text: str | None = priv.manifest_text if priv else media.get("manifestText")
    clean_variant = (variant_url or "").strip()
    if clean_variant and clean_variant != target_url:
        allowed_variants = {
            str(v.get("url") or "").strip()
            for v in (media.get("variants") or [])
            if isinstance(v, dict) and v.get("url")
        }
        if clean_variant not in allowed_variants:
            raise ValueError("所选清晰度地址不属于当前已解析的媒体流")
        clean_variant = await validate_public_http_url_async(clean_variant, allow_local_urls=allow_local_urls)
        master_host = (urlparse(target_url).hostname or "").lower()
        variant_host = (urlparse(clean_variant).hostname or "").lower()
        if variant_host != master_host:
            for key in [k for k in priv_headers if k.lower() == "cookie"]:
                priv_headers.pop(key, None)
        target_url = clean_variant
        manifest_text = None

    cast_title = (
        (title or "").strip()
        or str(media.get("title") or "").strip()
        or job.page_title
        or media_title_from_url(target_url)
    )
    resolved_poster = (poster_url or "").strip() or str(job.video_summary.get("posterUrl") or "").strip() or None
    fmt = str(media.get("format") or "other")
    use_proxy = bool(
        media.get("hasAntiLeech")
        or fmt == "hls"
        or manifest_text
        or any(k in priv_headers for k in ("Cookie", "Referer", "Origin"))
    )

    if use_proxy:
        session, proxy_url = proxy_mgr.register_stream_session(
            url=target_url,
            headers=priv_headers,
            format=fmt,
            mime_type=media.get("mimeType"),
            title=cast_title,
            cached_manifest=manifest_text,
        )
        probed_duration = (
            await proxy_mgr.probe_hls_duration(session) if session.is_hls else media.get("durationSec")
        )
        cast_mime = HLS_MIME_TYPE if session.is_hls else (media.get("mimeType") or session.mime_type)
        cast_kwargs: dict[str, Any] = {
            "url": proxy_url,
            "title": cast_title,
            "mime_type": cast_mime,
            "poster_url": resolved_poster,
            "source_type": "proxy",
            "start_position": start_position,
            "virtual_duration": probed_duration,
            "extra": {
                "stream_id": session.stream_id,
                "upstream_url": target_url,
                "page_url": job.url,
                "format": session.format,
            },
        }
        if device_target:
            cast_kwargs["device_target"] = device_target
        return await dlna.cast_url(**cast_kwargs)

    direct_kwargs: dict[str, Any] = {
        "url": target_url,
        "title": cast_title,
        "mime_type": media.get("mimeType"),
        "poster_url": resolved_poster,
        "source_type": "direct",
        "start_position": start_position,
        "extra": {"page_url": job.url},
    }
    if device_target:
        direct_kwargs["device_target"] = device_target
    return await dlna.cast_url(**direct_kwargs)
