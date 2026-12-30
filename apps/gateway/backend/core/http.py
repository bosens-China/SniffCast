"""Shared HTTP helpers: MIME/media-type picking, DLNA headers, byte ranges, and file/bytes/m3u8 responses."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlparse

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, Response

HLS_MIME_TYPE = "application/vnd.apple.mpegurl"
_DLNA_FLAGS = "DLNA.ORG_CI=0;DLNA.ORG_FLAGS=01700000000000000000000000000000"
DLNA_CONTENT_FEATURES = f"DLNA.ORG_OP=01;{_DLNA_FLAGS}"
DLNA_LIVE_CONTENT_FEATURES = f"DLNA.ORG_OP=00;{_DLNA_FLAGS}"
CONTENT_RANGE_TOTAL_RE = re.compile(r"bytes\s+\d+-\d+/(\d+|\*)", re.IGNORECASE)
CHROME_EXTENSION_ORIGIN_PATTERN = r"^chrome-extension://[a-z]{32}$"
_CHROME_EXTENSION_ORIGIN_RE = re.compile(CHROME_EXTENSION_ORIGIN_PATTERN)

MIME_MAP = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mkv": "video/x-matroska",
    ".m3u8": HLS_MIME_TYPE,
    ".ts": "video/MP2T",
    ".webm": "video/webm",
    ".flv": "video/x-flv",
    ".avi": "video/x-msvideo",
    ".mov": "video/quicktime",
    ".mp3": "audio/mpeg",
    ".flac": "audio/flac",
}


def guess_mime_type(url: str, explicit: str | None = None) -> str:
    if explicit:
        return explicit
    path = urlparse(url).path.lower()
    for ext, mime in MIME_MAP.items():
        if path.endswith(ext):
            return mime
    if "m3u8" in url.lower():
        return HLS_MIME_TYPE
    return "video/mp4"


def pick_media_type(upstream_ct: str | None, target_url: str, fallback_mime: str | None) -> str:
    """Prefer a meaningful upstream Content-Type, then the session fallback, then URL extension."""
    if upstream_ct:
        base_ct = upstream_ct.split(";", 1)[0].strip().lower()
        if base_ct and (base_ct != "application/octet-stream" or not fallback_mime):
            return upstream_ct
    if fallback_mime:
        return fallback_mime
    return guess_mime_type(target_url)


def dlna_headers(*, seekable: bool = True) -> dict[str, str]:
    """DLNA streaming headers; `seekable=False` advertises a live (non-byte-seekable) pipe."""
    return {
        "transferMode.dlna.org": "Streaming",
        "contentFeatures.dlna.org": DLNA_CONTENT_FEATURES if seekable else DLNA_LIVE_CONTENT_FEATURES,
    }


def parse_byte_range(range_header: str | None, total_size: int) -> tuple[int, int] | None:
    """Parse a single `bytes=start-end` / `bytes=-suffix` range into inclusive offsets."""
    if not range_header or not range_header.startswith("bytes=") or total_size <= 0:
        return None
    spec = range_header[6:].split(",")[0].strip()
    if "-" not in spec:
        return None
    start_s, end_s = spec.split("-", 1)
    try:
        if start_s == "":
            suffix = int(end_s)
            if suffix <= 0:
                return None
            start = max(0, total_size - suffix)
            end = total_size - 1
        else:
            start = int(start_s)
            end = int(end_s) if end_s else total_size - 1
    except ValueError:
        return None
    if start < 0 or start >= total_size or end < start:
        return None
    return start, min(end, total_size - 1)


def bytes_response(
    request: Request,
    data: bytes,
    media_type: str,
    headers: Mapping[str, str],
) -> Response:
    """Serve an in-memory payload with HEAD and single Range (206/416) support."""
    total = len(data)
    base = {"Accept-Ranges": "bytes", **headers}
    if request.method == "HEAD":
        return Response(status_code=200, media_type=media_type, headers={**base, "Content-Length": str(total)})
    range_header = request.headers.get("range")
    if range_header:
        parsed = parse_byte_range(range_header, total)
        if parsed is None:
            return Response(status_code=416, headers={**base, "Content-Range": f"bytes */{total}"})
        start, end = parsed
        sliced = data[start : end + 1]
        return Response(
            content=sliced,
            status_code=206,
            media_type=media_type,
            headers={**base, "Content-Range": f"bytes {start}-{end}/{total}", "Content-Length": str(len(sliced))},
        )
    return Response(content=data, status_code=200, media_type=media_type, headers={**base, "Content-Length": str(total)})


def serve_file(file_path: Path, media_type: str) -> Response:
    """Serve a local media file via Starlette (HEAD/Range/If-Range/416) with DLNA headers."""
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="Media file not found")
    return FileResponse(path=file_path, media_type=media_type, headers=dlna_headers())


def check_request_origin(request: Request) -> None:
    """Reject cross-origin web pages while allowing same-origin UI, extensions, and direct clients."""
    origin = (request.headers.get("origin") or "").strip()
    if not origin:
        return
    if _CHROME_EXTENSION_ORIGIN_RE.match(origin):
        return
    host = (request.headers.get("host") or "").strip()
    if host and origin.lower() == f"{request.url.scheme}://{host}".lower():
        return
    raise HTTPException(status_code=403, detail="禁止跨站网页访问该接口")


def playlist_response(method: str, text: str, *, cache_control: str = "no-cache") -> Response:
    """Return an m3u8 playlist (body omitted for HEAD) with CORS + DLNA streaming headers."""
    encoded = text.encode("utf-8")
    headers = {
        "Content-Length": str(len(encoded)),
        "Cache-Control": cache_control,
        "Access-Control-Allow-Origin": "*",
        "transferMode.dlna.org": "Streaming",
    }
    body = b"" if method == "HEAD" else encoded
    return Response(content=body, status_code=200, headers=headers, media_type=HLS_MIME_TYPE)
