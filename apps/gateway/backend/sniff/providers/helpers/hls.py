"""HLS (.m3u8) manifest parsing and URL resolution helpers."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin, urlparse

MIN_HLS_AD_DURATION_SEC = 30.0
MAX_CACHED_MANIFEST_CHARS = 1_048_576

_EXPLICIT_RES_RE = re.compile(r"(?:^|[^0-9])(\d{3,4})x(\d{3,4})(?:$|[^0-9])", re.IGNORECASE)


def infer_resolution_from_url(raw_url: str) -> str | None:
    lower = (raw_url or "").lower()
    m = _EXPLICIT_RES_RE.search(lower)
    if m:
        w, h = int(m.group(1)), int(m.group(2))
        if 320 <= w <= 7680 and 180 <= h <= 4320:
            return f"{w}x{h}"
    patterns = (
        (r"(?:^|[._\-/=?&])(2160p|4k|uhd)(?:$|[._\-/=?&])", "3840x2160"),
        (r"(?:^|[._\-/=?&])(1440p|2k)(?:$|[._\-/=?&])", "2560x1440"),
        (r"(?:^|[._\-/=?&])(1080p|fhd)(?:$|[._\-/=?&])", "1920x1080"),
        (r"(?:^|[._\-/=?&])(720p|hd)(?:$|[._\-/=?&])", "1280x720"),
        (r"(?:^|[._\-/=?&])480p(?:$|[._\-/=?&])", "854x480"),
    )
    for pat, res in patterns:
        if re.search(pat, lower):
            return res
    return None


def parse_hls_attributes(raw: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    i, n = 0, len(raw)
    while i < n:
        while i < n and raw[i] in ", \t":
            i += 1
        eq = raw.find("=", i)
        if eq == -1:
            break
        key = raw[i:eq].strip().upper()
        i = eq + 1
        if i < n and raw[i] == '"':
            i += 1
            start = i
            while i < n and raw[i] != '"':
                i += 1
            val = raw[start:i]
            if i < n and raw[i] == '"':
                i += 1
        else:
            start = i
            while i < n and raw[i] != ",":
                i += 1
            val = raw[start:i].strip()
        if key:
            attrs[key] = val
    return attrs


def parse_m3u8_manifest(text: str, base_url: str) -> dict[str, Any]:
    """Parse master or media HLS playlist text for variants, duration, ad detection, and fingerprint."""
    empty: dict[str, Any] = {
        "kind": "invalid",
        "isMaster": False,
        "isLive": False,
        "durationSec": None,
        "segmentCount": 0,
        "isLikelyAd": False,
        "isEncrypted": False,
        "variants": [],
        "resolution": None,
        "fingerprint": None,
        "blobHint": None,
    }
    if not text:
        return empty

    lines = [ln.strip() for ln in text.lstrip("\ufeff").splitlines() if ln.strip()]
    if not lines:
        return empty
    has_m3u = any(ln.startswith("#EXTM3U") for ln in lines)
    has_stream_inf = any(ln.startswith("#EXT-X-STREAM-INF:") for ln in lines)
    has_extinf = any(ln.startswith("#EXTINF:") for ln in lines)
    if not (has_m3u or has_stream_inf or has_extinf):
        return empty

    if has_stream_inf:
        return _parse_master_lines(lines, base_url, empty)
    if has_extinf:
        return _parse_media_lines(lines, base_url, empty)
    return empty


def _parse_master_lines(lines: list[str], base_url: str, empty: dict[str, Any]) -> dict[str, Any]:
    raw_variants: list[dict[str, Any]] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("#EXT-X-STREAM-INF:"):
            attrs = parse_hls_attributes(ln[len("#EXT-X-STREAM-INF:") :])
            uri_line = ""
            j = i + 1
            while j < len(lines):
                if not lines[j].startswith("#"):
                    uri_line = lines[j]
                    i = j
                    break
                if lines[j].startswith("#EXT-X-STREAM-INF:"):
                    i = j - 1
                    break
                j += 1
            if uri_line:
                resolved = urljoin(base_url, uri_line)
                bw = int(attrs["BANDWIDTH"]) if attrs.get("BANDWIDTH", "").isdigit() else None
                avg_bw = int(attrs["AVERAGE-BANDWIDTH"]) if attrs.get("AVERAGE-BANDWIDTH", "").isdigit() else None
                w, h, res = None, None, None
                if attrs.get("RESOLUTION"):
                    rm = re.match(r"^(\d+)x(\d+)$", attrs["RESOLUTION"], re.IGNORECASE)
                    if rm:
                        w, h = int(rm.group(1)), int(rm.group(2))
                        res = f"{w}x{h}"
                if not res:
                    res = infer_resolution_from_url(resolved)
                    if res:
                        parts = res.split("x")
                        w, h = int(parts[0]), int(parts[1])
                raw_variants.append(
                    {"url": resolved, "resolution": res, "width": w, "height": h, "bandwidth": bw or avg_bw}
                )
        i += 1

    raw_variants.sort(
        key=lambda v: (v.get("height") or 0, (v.get("width") or 0) * (v.get("height") or 0), v.get("bandwidth") or 0),
        reverse=True,
    )
    deduped: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    seen_heights: set[int] = set()
    for v in raw_variants:
        if v["url"] in seen_urls:
            continue
        vh = v.get("height")
        if isinstance(vh, int) and vh > 0 and vh in seen_heights:
            continue
        seen_urls.add(v["url"])
        if isinstance(vh, int) and vh > 0:
            seen_heights.add(vh)
        deduped.append(
            {
                "url": v["url"],
                "resolution": v.get("resolution"),
                "height": v.get("height"),
                "bandwidth": v.get("bandwidth"),
            }
        )
    top_res = deduped[0].get("resolution") if deduped else None
    count = len(deduped)
    hint: str | None = None
    if count > 1 and top_res:
        hint = f"HLS 主列表 · {count} 档画质 (最高 {top_res})"
    elif top_res:
        hint = f"HLS 主列表 · {top_res}"
    elif count > 0:
        hint = f"HLS 主列表 · {count} 路清晰度"
    fp = (
        "master:" + ",".join(f"{v.get('resolution') or ''}@{v.get('bandwidth') or ''}" for v in deduped)
        if deduped
        else None
    )
    return {
        **empty,
        "kind": "master",
        "isMaster": True,
        "variants": deduped,
        "resolution": top_res or infer_resolution_from_url(base_url),
        "fingerprint": fp,
        "blobHint": hint,
    }


def _parse_media_lines(lines: list[str], base_url: str, empty: dict[str, Any]) -> dict[str, Any]:
    total_dur = 0.0
    seg_count = 0
    has_endlist = False
    playlist_type = ""
    encrypted = False
    first_seg_path = ""
    for ln in lines:
        if ln.startswith("#EXTINF:"):
            dur_part = ln[len("#EXTINF:") :].split(",", 1)[0].strip()
            try:
                d = float(dur_part)
                if d >= 0:
                    total_dur += d
                    seg_count += 1
            except ValueError:
                pass
        elif ln.startswith("#EXT-X-ENDLIST"):
            has_endlist = True
        elif ln.startswith("#EXT-X-PLAYLIST-TYPE:"):
            playlist_type = ln[len("#EXT-X-PLAYLIST-TYPE:") :].strip().upper()
        elif ln.startswith("#EXT-X-KEY:"):
            kattrs = parse_hls_attributes(ln[len("#EXT-X-KEY:") :])
            if kattrs.get("METHOD", "").upper() not in ("", "NONE"):
                encrypted = True
        elif not ln.startswith("#") and not first_seg_path:
            first_seg_path = urlparse(urljoin(base_url, ln)).path or ln.split("?", 1)[0]

    dur_sec = round(total_dur, 2)
    is_live = not has_endlist and playlist_type != "VOD"
    is_ad = (not is_live) and seg_count > 0 and 0 < dur_sec < MIN_HLS_AD_DURATION_SEC
    fp = f"media:{first_seg_path}|{seg_count}|{round(dur_sec)}" if first_seg_path else None
    hint = "HLS 加密流 (AES-128) · 需本地代理转发" if encrypted else ("HLS 实时直播流" if is_live else None)
    return {
        **empty,
        "kind": "media",
        "isLive": is_live,
        "durationSec": round(dur_sec) if dur_sec > 0 else None,
        "segmentCount": seg_count,
        "isLikelyAd": is_ad,
        "isEncrypted": encrypted,
        "resolution": infer_resolution_from_url(base_url),
        "fingerprint": fp,
        "blobHint": hint,
    }
