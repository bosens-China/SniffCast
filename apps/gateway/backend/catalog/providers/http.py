"""SSRF-safe HTTP helper for catalog HTML and poster fetching with manual hop-by-hop redirect validation."""

from __future__ import annotations

import logging
import time
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from backend.network.cache import invalidate_http_route
from backend.network.router import select_http_route
from backend.sniff.models import validate_public_http_url_async

logger = logging.getLogger("sniffcast.catalog.http")

BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_RETRY_STATUS_CODES = frozenset({403, 502, 503, 504})
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
_MAX_REDIRECTS = 5
MAX_HTML_BYTES = 4 * 1024 * 1024
MAX_POSTER_BYTES = 5 * 1024 * 1024
ALLOWED_POSTER_MIME_TYPES = frozenset(
    {"image/jpeg", "image/jpg", "image/png", "image/webp", "image/gif", "image/avif"}
)


async def _read_bounded_bytes(resp: httpx.Response, max_bytes: int, limit_error: str) -> bytes:
    chunks: list[bytes] = []
    total = 0
    async for chunk in resp.aiter_bytes(chunk_size=65536):
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise ValueError(limit_error)
        chunks.append(chunk)
    return b"".join(chunks)


async def _send_html_with_safe_redirects(
    method: str,
    url: str,
    *,
    params: dict[str, Any] | None,
    data: dict[str, Any] | None,
    headers: dict[str, str] | None,
    timeout_sec: float,
    last_hop: list[str],
) -> tuple[int, str]:
    cur_url = await validate_public_http_url_async(url)
    last_hop[0] = cur_url
    cur_method = method.upper()
    cur_params = params
    cur_data = data
    base_headers = {
        "User-Agent": BROWSER_USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    if headers:
        base_headers.update(headers)

    timeout = httpx.Timeout(connect=8.0, read=timeout_sec, write=8.0, pool=8.0)
    for _ in range(_MAX_REDIRECTS + 1):
        last_hop[0] = cur_url
        decision = await select_http_route(
            cur_url, headers=base_headers, prefer_direct=True, follow_redirects=False
        )
        async with httpx.AsyncClient(
            follow_redirects=False,
            trust_env=False,
            proxy=decision.proxy_url,
            timeout=timeout,
        ) as client:
            async with client.stream(
                cur_method,
                cur_url,
                params=cur_params,
                data=cur_data,
                headers=base_headers,
            ) as resp:
                if resp.status_code in _REDIRECT_STATUS_CODES:
                    location = (resp.headers.get("location") or "").strip()
                    if not location:
                        return resp.status_code, ""
                    next_url = urljoin(str(resp.url), location)
                    cur_url = await validate_public_http_url_async(next_url)
                    cur_params = None
                    if resp.status_code in (301, 302, 303):
                        cur_method = "GET"
                        cur_data = None
                    continue

                if resp.status_code in _RETRY_STATUS_CODES:
                    return resp.status_code, ""
                resp.raise_for_status()
                raw = await _read_bounded_bytes(resp, MAX_HTML_BYTES, "网页响应体积超过限制")
                encoding = resp.charset_encoding or "utf-8"
                return resp.status_code, raw.decode(encoding, errors="replace")

    raise RuntimeError("网页重定向次数过多")


async def fetch_html(
    url: str,
    *,
    method: str = "GET",
    params: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout_sec: float = 12.0,
) -> str:
    """Fetch HTML text from a public URL with per-hop SSRF validation and route invalidation retry."""
    clean_url = await validate_public_http_url_async(url)
    last_exc: Exception | None = None

    for attempt in range(2):
        last_hop = [clean_url]
        try:
            status, text = await _send_html_with_safe_redirects(
                method,
                clean_url,
                params=params,
                data=data,
                headers=headers,
                timeout_sec=timeout_sec,
                last_hop=last_hop,
            )
            if status in _RETRY_STATUS_CODES:
                if attempt == 0:
                    invalidate_http_route(last_hop[0])
                    continue
                raise httpx.HTTPStatusError(
                    f"HTTP {status}",
                    request=httpx.Request(method, last_hop[0]),
                    response=httpx.Response(status),
                )
            return text
        except httpx.HTTPError as exc:
            last_exc = exc
            if attempt == 0:
                invalidate_http_route(last_hop[0])
                continue
            raise
    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"无法获取页面内容: {clean_url}")


async def _fetch_image_with_safe_redirects(
    url: str,
    *,
    req_headers: dict[str, str],
    timeout_sec: float,
    last_hop: list[str],
) -> tuple[int, bytes, str]:
    cur_url = await validate_public_http_url_async(url)
    timeout = httpx.Timeout(connect=6.0, read=timeout_sec, write=6.0, pool=6.0)

    for _ in range(_MAX_REDIRECTS + 1):
        last_hop[0] = cur_url
        decision = await select_http_route(
            cur_url, headers=req_headers, prefer_direct=True, follow_redirects=False
        )
        async with httpx.AsyncClient(
            follow_redirects=False,
            trust_env=False,
            proxy=decision.proxy_url,
            timeout=timeout,
        ) as client:
            async with client.stream("GET", cur_url, headers=req_headers) as resp:
                if resp.status_code in _REDIRECT_STATUS_CODES:
                    location = (resp.headers.get("location") or "").strip()
                    if not location:
                        raise ValueError("海报重定向目标无效")
                    cur_url = await validate_public_http_url_async(urljoin(str(resp.url), location))
                    continue

                if resp.status_code in _RETRY_STATUS_CODES:
                    return resp.status_code, b"", ""
                resp.raise_for_status()
                content_type = (resp.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
                if content_type not in ALLOWED_POSTER_MIME_TYPES:
                    raise ValueError("目标地址不是受支持的海报图片格式")
                data = await _read_bounded_bytes(resp, MAX_POSTER_BYTES, "海报图片体积超过限制")
                return resp.status_code, data, content_type

    raise RuntimeError("海报重定向次数过多")


async def fetch_image_bytes(
    url: str,
    *,
    timeout_sec: float = 10.0,
) -> tuple[bytes, str]:
    """Fetch raster poster image bytes safely (per-hop SSRF checked, SVG blocked, <= 5 MB)."""
    clean_url = await validate_public_http_url_async(url)
    req_headers: dict[str, str] = {
        "User-Agent": BROWSER_USER_AGENT,
        "Accept": "image/avif,image/webp,image/png,image/jpeg,image/gif,*/*;q=0.5",
    }

    for attempt in range(2):
        last_hop = [clean_url]
        try:
            status, data, content_type = await _fetch_image_with_safe_redirects(
                clean_url, req_headers=req_headers, timeout_sec=timeout_sec, last_hop=last_hop
            )
            if status in _RETRY_STATUS_CODES:
                if attempt == 0:
                    invalidate_http_route(last_hop[0])
                    continue
                raise httpx.HTTPStatusError(
                    f"HTTP {status}",
                    request=httpx.Request("GET", last_hop[0]),
                    response=httpx.Response(status),
                )
            return data, content_type
        except httpx.HTTPError:
            if attempt == 0:
                invalidate_http_route(last_hop[0])
                continue
            raise

    raise RuntimeError("海报加载失败")


def _describe_probe_error(exc: Exception) -> str:
    if isinstance(exc, httpx.TimeoutException):
        return "连接超时"
    if isinstance(exc, (httpx.ConnectError, httpx.NetworkError)):
        return "无法连接"
    if isinstance(exc, httpx.RemoteProtocolError):
        return "连接被重置"
    return "连接失败"


def _describe_probe_status(status_code: int) -> str:
    if status_code == 403:
        return "访问被拒绝 (HTTP 403)"
    if status_code in (502, 503, 504):
        return f"服务异常 (HTTP {status_code})"
    return f"HTTP {status_code}"


async def probe_site_reachability(
    url: str,
    *,
    prefer_direct: bool = True,
    timeout_sec: float = 4.0,
) -> dict[str, Any]:
    """Lightweight SSRF-safe reachability probe using SniffCast's active HTTP route."""
    try:
        clean_url = await validate_public_http_url_async(url)
    except Exception:
        return {"ok": False, "status_code": None, "latency_ms": None, "route": "direct", "error": "域名地址无效或不可用"}

    req_headers: dict[str, str] = {
        "User-Agent": BROWSER_USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Encoding": "identity",
    }
    if "generate_204" not in urlparse(clean_url).path.lower():
        req_headers["Range"] = "bytes=0-0"

    timeout = httpx.Timeout(connect=timeout_sec, read=timeout_sec, write=timeout_sec, pool=timeout_sec)
    last_result: dict[str, Any] = {"ok": False, "status_code": None, "latency_ms": None, "route": "direct", "error": "连接失败"}

    for attempt in range(2):
        decision = await select_http_route(
            clean_url,
            headers=req_headers,
            prefer_direct=prefer_direct,
            probe_timeout=min(2.5, timeout_sec),
            follow_redirects=False,
        )
        t0 = time.monotonic()
        try:
            async with httpx.AsyncClient(
                follow_redirects=False,
                trust_env=False,
                proxy=decision.proxy_url,
                timeout=timeout,
            ) as client:
                async with client.stream("GET", clean_url, headers=req_headers) as resp:
                    elapsed_ms = round((time.monotonic() - t0) * 1000.0, 1)
                    if 200 <= resp.status_code < 400:
                        return {
                            "ok": True,
                            "status_code": resp.status_code,
                            "latency_ms": elapsed_ms,
                            "route": decision.route,
                            "error": None,
                        }
                    last_result = {
                        "ok": False,
                        "status_code": resp.status_code,
                        "latency_ms": elapsed_ms,
                        "route": decision.route,
                        "error": _describe_probe_status(resp.status_code),
                    }
                    if (
                        attempt == 0
                        and resp.status_code in _RETRY_STATUS_CODES
                        and decision.reason not in ("no_system_proxy", "system_proxy_unreachable")
                        and invalidate_http_route(clean_url, prefer_direct=prefer_direct) > 0
                    ):
                        continue
                    return last_result
        except httpx.HTTPError as exc:
            last_result = {
                "ok": False,
                "status_code": None,
                "latency_ms": None,
                "route": decision.route,
                "error": _describe_probe_error(exc),
            }
            if (
                attempt == 0
                and decision.reason not in ("no_system_proxy", "system_proxy_unreachable")
                and invalidate_http_route(clean_url, prefer_direct=prefer_direct) > 0
            ):
                continue
            return last_result
        except Exception:
            return {
                "ok": False,
                "status_code": None,
                "latency_ms": None,
                "route": decision.route,
                "error": "连接失败",
            }
    return last_result
