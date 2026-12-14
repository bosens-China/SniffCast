"""Media request filtering, header redaction, response building, and stream merging helpers."""

from __future__ import annotations

import re
import secrets
import time
from typing import Any
from urllib.parse import urlparse

from backend.sniff.providers.helpers.hls import (
    MAX_CACHED_MANIFEST_CHARS,
    MIN_HLS_AD_DURATION_SEC,
    infer_resolution_from_url,
    parse_m3u8_manifest,
)

MIN_DIRECT_VIDEO_BYTES = 1024 * 1024

_EXCLUDED_PATH_EXT_RE = re.compile(
    r"\.(ts|m4s|m4f|cmfv|cmfa|key|vtt|srt|ass|ssa|jpg|jpeg|png|webp|gif|svg|ico|bmp|avif|"
    r"css|js|mjs|cjs|map|json|woff|woff2|ttf|otf|eot|html|htm|txt|pdf|zip)$",
    re.IGNORECASE,
)
_NON_MEDIA_MIME_PREFIXES = ("text/", "image/", "font/")
_NON_MEDIA_MIME_EXACT = frozenset(
    {
        "application/json",
        "application/javascript",
        "application/x-javascript",
        "application/ecmascript",
        "application/xhtml+xml",
        "video/mp2t",
        "video/mp2p",
    }
)
_AD_MEDIA_HOST_RE = re.compile(
    r"(^|\.)(doubleclick\.net|googlesyndication\.com|googleadservices\.com|"
    r"imasdk\.googleapis\.com|adservice\.google\.com|adsrvr\.org)$",
    re.IGNORECASE,
)
_YOUTUBE_HOST_RE = re.compile(r"(^|\.)(youtube\.com|youtu\.be|youtube-nocookie\.com)$", re.IGNORECASE)
_CONTENT_RANGE_TOTAL_RE = re.compile(r"/\s*(\d+)\s*$")


def is_ad_media_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return bool(host and _AD_MEDIA_HOST_RE.search(host))


def is_youtube_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return bool(host and _YOUTUBE_HOST_RE.search(host))


def parse_content_range_total(content_range: str | None) -> int:
    if not content_range:
        return 0
    m = _CONTENT_RANGE_TOTAL_RE.search(content_range)
    if not m:
        return 0
    try:
        total = int(m.group(1))
        return total if total > 0 else 0
    except ValueError:
        return 0


def detect_media_format(url: str, content_type: str = "") -> str | None:
    parsed = urlparse((url or "").strip())
    if parsed.scheme.lower() not in ("http", "https"):
        return None
    pathname = parsed.path.lower()
    mime = (content_type or "").split(";", 1)[0].strip().lower()

    if _EXCLUDED_PATH_EXT_RE.search(pathname):
        return None
    if mime:
        if mime in _NON_MEDIA_MIME_EXACT or any(mime.startswith(p) for p in _NON_MEDIA_MIME_PREFIXES):
            return None

    if (
        pathname.endswith(".m3u8")
        or pathname.endswith(".m3u")
        or ".m3u8/" in pathname
        or mime
        in (
            "application/vnd.apple.mpegurl",
            "application/x-mpegurl",
            "audio/mpegurl",
            "audio/x-mpegurl",
            "vnd.apple.mpegurl",
        )
    ):
        return "hls"
    if pathname.endswith(".mpd") or mime == "application/dash+xml":
        return "dash"
    if pathname.endswith(".mkv") or mime in ("video/x-matroska", "video/matroska"):
        return "mkv"
    if pathname.endswith(".flv") or mime in ("video/x-flv", "video/flv"):
        return "flv"
    if pathname.endswith((".mp4", ".m4v")) or mime == "video/mp4":
        return "mp4"
    if mime.startswith("video/") or pathname.endswith((".webm", ".mov")):
        return "other"
    return None


def should_capture_media_request(
    url: str,
    *,
    content_type: str = "",
    content_length: int | None = None,
    content_range: str | None = None,
    status_code: int | None = None,
    page_url: str = "",
) -> tuple[bool, str | None, int | None, str | None]:
    """Filter captured media requests mirroring extension `shouldCaptureMediaRequest`."""
    if status_code is not None and (status_code < 200 or status_code >= 400):
        return False, None, None, "http_status"
    if is_ad_media_url(url):
        return False, None, None, "ad_host"

    lower_url = url.lower()
    if "googlevideo.com" in lower_url and ("videoplayback" in lower_url or is_youtube_host(page_url)):
        return False, None, None, "youtube_chunk"

    fmt = detect_media_format(url, content_type)
    if not fmt:
        return False, None, None, "unsupported_format"

    range_total = parse_content_range_total(content_range)
    raw_len = content_length if (content_length is not None and content_length > 0) else 0
    effective_size: int | None = range_total if range_total > 0 else (raw_len if raw_len > 0 else None)

    if fmt not in ("hls", "dash") and effective_size is not None and effective_size < MIN_DIRECT_VIDEO_BYTES:
        return False, fmt, effective_size, "below_min_size"

    return True, fmt, effective_size, None


def extract_private_headers(raw_headers: dict[str, str], *, no_referrer: bool = False) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in raw_headers.items():
        if not v or not str(v).strip():
            continue
        low = k.strip().lower()
        val = str(v).strip()
        if low == "cookie":
            out["Cookie"] = val
        elif low == "referer" and not no_referrer:
            out["Referer"] = val
        elif low == "origin" and not no_referrer:
            out["Origin"] = val
        elif low == "user-agent":
            out["User-Agent"] = val
    return out


def redact_public_headers(headers: dict[str, str]) -> dict[str, str]:
    """Build camelCase public headers dict with `cookie` strictly omitted."""
    public: dict[str, str] = {}
    for k, v in headers.items():
        if not v or not str(v).strip():
            continue
        low = k.strip().lower()
        val = str(v).strip()
        if low == "cookie":
            continue
        if low == "referer":
            public["referer"] = val
        elif low == "origin":
            public["origin"] = val
        elif low in ("user-agent", "useragent", "user_agent"):
            public["userAgent"] = val
    return public


def build_captured_media_item(
    *,
    resp_url: str,
    page_url: str,
    fmt: str,
    content_type: str,
    eff_size: int | None,
    req_headers_raw: dict[str, str],
    hls_body: str = "",
) -> tuple[dict[str, Any], dict[str, str], str | None] | None:
    """Build `(public_media_dict, private_headers, manifest_text)` or return None if dropped as an ad."""
    priv_headers = extract_private_headers(req_headers_raw)
    manifest_text: str | None = None
    duration_sec: int | None = None
    resolution: str | None = infer_resolution_from_url(resp_url)
    variants: list[dict[str, Any]] | None = None
    blob_hint: str | None = None
    fingerprint: str | None = None
    is_encrypted = False

    if fmt == "hls" and hls_body:
        parsed_m3u8 = parse_m3u8_manifest(hls_body, resp_url)
        if parsed_m3u8["kind"] == "media" and parsed_m3u8["isLikelyAd"]:
            return None
        if parsed_m3u8["kind"] != "invalid":
            if len(hls_body) <= MAX_CACHED_MANIFEST_CHARS:
                manifest_text = hls_body
            duration_sec = parsed_m3u8.get("durationSec")
            resolution = parsed_m3u8.get("resolution") or resolution
            if parsed_m3u8.get("variants"):
                variants = parsed_m3u8["variants"]
            blob_hint = parsed_m3u8.get("blobHint")
            fingerprint = parsed_m3u8.get("fingerprint")
            is_encrypted = bool(parsed_m3u8.get("isEncrypted"))

    has_anti_leech = bool(
        priv_headers.get("Cookie")
        or priv_headers.get("Referer")
        or priv_headers.get("Origin")
        or is_encrypted
    )
    media_item: dict[str, Any] = {
        "id": f"pw_{int(time.time() * 1000)}_{secrets.token_hex(3)}",
        "url": resp_url,
        "title": "",
        "format": fmt,
        "sourceKind": "direct",
        "mimeType": content_type.split(";", 1)[0].strip() or None,
        "sizeBytes": eff_size,
        "durationSec": duration_sec,
        "resolution": resolution,
        "variants": variants,
        "hasAntiLeech": has_anti_leech,
        "headers": redact_public_headers(priv_headers),
        "isBlobBacked": False,
        "blobHint": blob_hint,
        "fingerprint": fingerprint,
        "manifestText": manifest_text,
        "pageUrl": page_url,
        "tabId": 0,
        "detectedAt": int(time.time() * 1000),
    }
    return media_item, priv_headers, manifest_text


def _is_same_stream(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a["url"] == b["url"]:
        return True
    if any(v.get("url") == b["url"] for v in (a.get("variants") or [])):
        return True
    if any(v.get("url") == a["url"] for v in (b.get("variants") or [])):
        return True
    if a.get("fingerprint") and b.get("fingerprint") and a["fingerprint"] == b["fingerprint"]:
        return True
    if (
        a.get("format") == "hls"
        and b.get("format") == "hls"
        and a.get("durationSec") is not None
        and b.get("durationSec") is not None
        and a["durationSec"] >= MIN_HLS_AD_DURATION_SEC
        and abs(a["durationSec"] - b["durationSec"]) <= 2
    ):
        ha = (urlparse(a["url"]).hostname or "").lower()
        hb = (urlparse(b["url"]).hostname or "").lower()
        if ha and ha == hb:
            return True
    return False


def merge_sniffed_media(
    existing: list[dict[str, Any]],
    incoming: dict[str, Any],
    max_items: int = 30,
) -> tuple[list[dict[str, Any]], str]:
    """Merge an incoming SniffedMedia dict into existing list; return `(updated_list, kept_media_id)`."""
    idx = next((i for i, item in enumerate(existing) if _is_same_stream(item, incoming)), -1)
    if idx == -1:
        return [incoming, *existing][:max_items], str(incoming["id"])

    cur = existing[idx]
    rest = [it for i, it in enumerate(existing) if i != idx]
    cur_master = len(cur.get("variants") or []) > 1
    inc_master = len(incoming.get("variants") or []) > 1
    shared = {
        "sizeBytes": max(cur.get("sizeBytes") or 0, incoming.get("sizeBytes") or 0) or None,
        "hasAntiLeech": bool(cur.get("hasAntiLeech") or incoming.get("hasAntiLeech")),
        "isBlobBacked": bool(cur.get("isBlobBacked") or incoming.get("isBlobBacked")),
        "sourceKind": (
            "blob_resolved"
            if (cur.get("sourceKind") == "blob_resolved" or incoming.get("sourceKind") == "blob_resolved")
            else cur.get("sourceKind", "direct")
        ),
        "detectedAt": max(int(cur.get("detectedAt") or 0), int(incoming.get("detectedAt") or 0)),
    }

    if cur_master and not inc_master:
        merged = {
            **cur,
            **shared,
            "title": cur.get("title") or incoming.get("title") or "",
            "mimeType": cur.get("mimeType") or incoming.get("mimeType"),
            "durationSec": cur.get("durationSec") if cur.get("durationSec") is not None else incoming.get("durationSec"),
            "headers": {**(incoming.get("headers") or {}), **(cur.get("headers") or {})},
        }
        return [merged, *rest][:max_items], str(merged["id"])

    if not cur_master and inc_master:
        merged = {
            **incoming,
            **shared,
            "id": cur["id"],
            "title": incoming.get("title") or cur.get("title") or "",
            "mimeType": incoming.get("mimeType") or cur.get("mimeType"),
            "durationSec": incoming.get("durationSec") if incoming.get("durationSec") is not None else cur.get("durationSec"),
            "headers": {**(cur.get("headers") or {}), **(incoming.get("headers") or {})},
        }
        return [merged, *rest][:max_items], str(merged["id"])

    newer = int(incoming.get("detectedAt") or 0) >= int(cur.get("detectedAt") or 0)
    merged = {
        **cur,
        **shared,
        "url": incoming["url"] if newer else cur["url"],
        "title": cur.get("title") or incoming.get("title") or "",
        "mimeType": incoming.get("mimeType") or cur.get("mimeType"),
        "durationSec": incoming.get("durationSec") if incoming.get("durationSec") is not None else cur.get("durationSec"),
        "resolution": incoming.get("resolution") or cur.get("resolution"),
        "variants": incoming["variants"] if (incoming.get("variants") or []) else cur.get("variants"),
        "headers": (
            {**(cur.get("headers") or {}), **(incoming.get("headers") or {})}
            if newer
            else {**(incoming.get("headers") or {}), **(cur.get("headers") or {})}
        ),
        "blobHint": incoming.get("blobHint") or cur.get("blobHint"),
        "fingerprint": incoming.get("fingerprint") or cur.get("fingerprint"),
        "manifestText": (
            incoming.get("manifestText") or cur.get("manifestText")
            if newer
            else cur.get("manifestText") or incoming.get("manifestText")
        ),
    }
    return [merged, *rest][:max_items], str(merged["id"])
