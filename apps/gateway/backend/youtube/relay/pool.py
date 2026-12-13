"""Upstream YouTube chunk planning, pre-warmed SSL socket pooling, and chunked-&range= fetching."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import dataclass, field
import re
import ssl
from urllib.parse import parse_qs, urlsplit

import httpx

from backend.core.http import CONTENT_RANGE_TOTAL_RE

VIDEO_CHUNK_BYTES = 2 * 1024 * 1024  # 2 MiB bounded chunks
AUDIO_CHUNK_BYTES = 512 * 1024  # 512 KiB bounded chunks
FIRST_CHUNK_BYTES = 512 * 1024  # 512 KiB initial chunk covers MP4 moov+sidx probe in 1 round-trip
SECOND_CHUNK_BYTES = 1024 * 1024  # 1 MiB second ramp chunk
VIDEO_CONCURRENCY = 3
AUDIO_CONCURRENCY = 2
MAX_CHUNK_RETRIES = 6
MAX_RECENT_CHUNKS = 4
LOOPBACK_WRITE_SIZE = 65536
MAX_HTTP_HEADER_BYTES = 32768

# Pre-build SSLContext once so rotating an AsyncClient on 403 never blocks the event loop (~0ms vs ~300ms)
_SHARED_SSL_CONTEXT = ssl.create_default_context()

_RANGE_QUERY_RE = re.compile(r"([?&])range=[^&]*(&?)")
_STRIP_UPSTREAM_HEADERS = frozenset(
    {"host", "range", "accept-encoding", "connection", "content-length"}
)


def is_youtube_cdn_url(url: str) -> bool:
    """Return True when `url` is a direct googlevideo.com media stream."""
    if not url or not url.startswith(("http://", "https://")):
        return False
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if not (host == "googlevideo.com" or host.endswith(".googlevideo.com")):
        return False
    path = parsed.path.lower()
    return not (path.endswith(".m3u8") or "manifest" in host)


def extract_url_clen(url: str) -> int | None:
    """Extract exact total byte size from a YouTube `clen=` query parameter if present."""
    if not url:
        return None
    try:
        vals = parse_qs(urlsplit(url).query).get("clen")
        if vals:
            clen = int(vals[0])
            if clen > 0:
                return clen
    except (ValueError, TypeError):
        pass
    return None


def with_youtube_query_range(url: str, start: int, end: int) -> str:
    """Append or replace `&range=start-end` without re-encoding signed YouTube query params."""

    def _strip_match(match: re.Match[str]) -> str:
        lead, trail = match.group(1), match.group(2)
        if lead == "?" and trail == "&":
            return "?"
        if lead == "&" and trail == "&":
            return "&"
        return ""

    cleaned = _RANGE_QUERY_RE.sub(_strip_match, url).rstrip("?&")
    sep = "&" if "?" in cleaned else "?"
    return f"{cleaned}{sep}range={start}-{end}"


def sanitize_upstream_headers(headers: dict[str, str] | None) -> dict[str, str]:
    """Prepare clean upstream HTTP headers preserving yt-dlp client User-Agent."""
    out: dict[str, str] = {"Accept-Encoding": "identity"}
    if headers:
        for k, v in headers.items():
            if k and v and k.strip().lower() not in _STRIP_UPSTREAM_HEADERS:
                out[k.strip()] = str(v).strip()
    return out


def build_chunk_plan(start: int, end: int, steady_chunk_size: int) -> list[tuple[int, int]]:
    """Build progressive chunk ranges: 512 KiB -> 1 MiB -> steady_chunk_size."""
    if start > end:
        return []
    plan: list[tuple[int, int]] = []
    cur = start
    for ramp_size in (FIRST_CHUNK_BYTES, SECOND_CHUNK_BYTES):
        if cur > end:
            break
        step = min(ramp_size, steady_chunk_size)
        c_end = min(cur + step - 1, end)
        plan.append((cur, c_end))
        cur = c_end + 1
    while cur <= end:
        c_end = min(cur + steady_chunk_size - 1, end)
        plan.append((cur, c_end))
        cur = c_end + 1
    return plan


@dataclass
class RelayTarget:
    token: str
    session_id: str
    url: str
    headers: dict[str, str]
    proxy_url: str | None
    total_size: int | None
    chunk_size: int
    concurrency: int
    use_query_range: bool
    max_retries: int = MAX_CHUNK_RETRIES
    verified_clients: list[httpx.AsyncClient] = field(default_factory=list)
    inflight_chunks: dict[tuple[int, int], asyncio.Task[bytes]] = field(default_factory=dict)
    recent_chunks: OrderedDict[tuple[int, int], bytes] = field(default_factory=OrderedDict)
    probe_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    closed: bool = False

    def checkout_client(self) -> httpx.AsyncClient:
        while self.verified_clients:
            client = self.verified_clients.pop()
            if not client.is_closed:
                return client
        return httpx.AsyncClient(
            trust_env=False,
            follow_redirects=True,
            proxy=self.proxy_url,
            verify=_SHARED_SSL_CONTEXT,
            timeout=httpx.Timeout(connect=2.2, read=10.0, write=10.0, pool=3.0),
            limits=httpx.Limits(
                max_connections=1,
                max_keepalive_connections=1,
                keepalive_expiry=45.0,
            ),
        )

    async def checkin_client(self, client: httpx.AsyncClient) -> None:
        if self.closed or len(self.verified_clients) >= self.concurrency + 2:
            await client.aclose()
            return
        self.verified_clients.append(client)

    def remember_chunk(self, key: tuple[int, int], data: bytes) -> None:
        if self.closed:
            return
        self.recent_chunks[key] = data
        self.recent_chunks.move_to_end(key)
        while len(self.recent_chunks) > MAX_RECENT_CHUNKS:
            self.recent_chunks.popitem(last=False)

    async def aclose(self) -> None:
        self.closed = True
        tasks = list(self.inflight_chunks.values())
        self.inflight_chunks.clear()
        self.recent_chunks.clear()
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        clients = list(self.verified_clients)
        self.verified_clients.clear()
        for client in clients:
            try:
                await client.aclose()
            except Exception:
                pass


async def ensure_target_total_size(target: RelayTarget) -> int | None:
    if target.total_size is not None and target.total_size > 0:
        return target.total_size
    async with target.probe_lock:
        if target.total_size is not None and target.total_size > 0:
            return target.total_size
        for attempt in range(target.max_retries):
            client = target.checkout_client()
            probe_headers = {**target.headers, "Range": "bytes=0-0"}
            try:
                req = client.build_request("GET", target.url, headers=probe_headers)
                resp = await client.send(req, stream=True)
                status = resp.status_code
                cr = resp.headers.get("content-range") or ""
                cl = resp.headers.get("content-length") or ""
                await resp.aclose()
                if status == 206 and cr:
                    match = CONTENT_RANGE_TOTAL_RE.search(cr)
                    if match and match.group(1) != "*":
                        target.total_size = int(match.group(1))
                        await target.checkin_client(client)
                        return target.total_size
                if status == 200 and cl.isdigit() and int(cl) > 0:
                    target.total_size = int(cl)
                    await client.aclose()
                    return target.total_size
                await client.aclose()
            except Exception:
                await client.aclose()
            if attempt + 1 < target.max_retries:
                await asyncio.sleep(0.04 * (attempt + 1))
        return None


async def fetch_target_chunk(target: RelayTarget, start: int, end: int) -> bytes:
    expected_len = end - start + 1
    last_error = "unknown"
    for attempt in range(target.max_retries):
        if target.closed:
            raise asyncio.CancelledError("Relay target closed")
        client = target.checkout_client()
        use_q = target.use_query_range
        req_url = with_youtube_query_range(target.url, start, end) if use_q else target.url
        req_headers = (
            dict(target.headers)
            if use_q
            else {**target.headers, "Range": f"bytes={start}-{end}"}
        )
        try:
            req = client.build_request("GET", req_url, headers=req_headers)
            resp = await client.send(req, stream=True)
            status = resp.status_code
            if status in (200, 206):
                cl_hdr = resp.headers.get("content-length")
                if (
                    use_q
                    and status == 200
                    and cl_hdr
                    and cl_hdr.isdigit()
                    and int(cl_hdr) > expected_len + 64
                ):
                    await resp.aclose()
                    await client.aclose()
                    target.use_query_range = False
                    continue

                chunks: list[bytes] = []
                received = 0
                try:
                    async for piece in resp.aiter_bytes(LOOPBACK_WRITE_SIZE):
                        if not piece:
                            continue
                        remaining = expected_len - received
                        if len(piece) > remaining:
                            chunks.append(piece[:remaining])
                            received += remaining
                            break
                        chunks.append(piece)
                        received += len(piece)
                finally:
                    await resp.aclose()

                data = b"".join(chunks)
                if len(data) == expected_len:
                    await target.checkin_client(client)
                    target.remember_chunk((start, end), data)
                    return data
                last_error = f"short_read_{len(data)}_of_{expected_len}"
                await client.aclose()
            else:
                last_error = f"http_{status}"
                await resp.aclose()
                await client.aclose()
        except asyncio.CancelledError:
            await client.aclose()
            raise
        except Exception as exc:
            last_error = type(exc).__name__
            await client.aclose()

        if attempt + 1 < target.max_retries:
            await asyncio.sleep(min(0.25, 0.04 * (attempt + 1)))

    raise RuntimeError(
        f"YouTubeChunkRelay chunk {start}-{end} failed after {target.max_retries} attempts ({last_error})"
    )
