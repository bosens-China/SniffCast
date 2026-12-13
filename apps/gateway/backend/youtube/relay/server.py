"""Local loopback chunked-&range= HTTP server for YouTube streams."""

from __future__ import annotations

import asyncio
import logging
import secrets
from urllib.parse import urlsplit

from backend.core.http import parse_byte_range
from backend.youtube.relay.pool import (
    AUDIO_CHUNK_BYTES,
    AUDIO_CONCURRENCY,
    FIRST_CHUNK_BYTES,
    LOOPBACK_WRITE_SIZE,
    MAX_CHUNK_RETRIES,
    MAX_HTTP_HEADER_BYTES,
    MAX_RECENT_CHUNKS,
    SECOND_CHUNK_BYTES,
    VIDEO_CHUNK_BYTES,
    VIDEO_CONCURRENCY,
    RelayTarget,
    build_chunk_plan,
    ensure_target_total_size,
    extract_url_clen,
    fetch_target_chunk,
    is_youtube_cdn_url,
    sanitize_upstream_headers,
    with_youtube_query_range,
)

__all__ = [
    "AUDIO_CHUNK_BYTES",
    "AUDIO_CONCURRENCY",
    "FIRST_CHUNK_BYTES",
    "LOOPBACK_WRITE_SIZE",
    "MAX_CHUNK_RETRIES",
    "MAX_HTTP_HEADER_BYTES",
    "MAX_RECENT_CHUNKS",
    "SECOND_CHUNK_BYTES",
    "VIDEO_CHUNK_BYTES",
    "VIDEO_CONCURRENCY",
    "RelayTarget",
    "YouTubeChunkRelay",
    "build_chunk_plan",
    "extract_url_clen",
    "is_youtube_cdn_url",
    "sanitize_upstream_headers",
    "with_youtube_query_range",
]

logger = logging.getLogger("sniffcast.youtube.relay")


class YouTubeChunkRelay:
    """Local 127.0.0.1 HTTP Range server translating open-ended streams into concurrent chunks."""

    def __init__(self) -> None:
        self._server: asyncio.AbstractServer | None = None
        self._port: int = 0
        self._server_loop: asyncio.AbstractEventLoop | None = None
        self._start_lock: asyncio.Lock | None = None
        self._start_lock_loop: asyncio.AbstractEventLoop | None = None
        self._targets: dict[str, RelayTarget] = {}
        self._active_writers: set[asyncio.StreamWriter] = set()

    @property
    def port(self) -> int:
        return self._port

    def _get_start_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._start_lock is None or self._start_lock_loop is not loop:
            self._start_lock = asyncio.Lock()
            self._start_lock_loop = loop
        return self._start_lock

    async def ensure_started(self) -> int:
        """Start the loopback HTTP relay on an ephemeral port if not already running."""
        loop = asyncio.get_running_loop()
        if self._server is not None and self._server.is_serving() and self._server_loop is loop:
            return self._port

        async with self._get_start_lock():
            if self._server is not None and self._server.is_serving() and self._server_loop is loop:
                return self._port
            if self._server is not None:
                await self._close_server_only()

            server = await asyncio.start_server(
                self._handle_connection,
                host="127.0.0.1",
                port=0,
                backlog=64,
            )
            sockets = server.sockets
            if not sockets:
                server.close()
                raise RuntimeError("YouTubeChunkRelay failed to bind loopback socket")
            self._server = server
            self._port = int(sockets[0].getsockname()[1])
            self._server_loop = loop
            logger.debug("YouTubeChunkRelay listening on 127.0.0.1:%d", self._port)
            return self._port

    async def _close_server_only(self) -> None:
        srv = self._server
        self._server = None
        self._port = 0
        self._server_loop = None
        for writer in list(self._active_writers):
            try:
                writer.close()
            except Exception:
                pass
        self._active_writers.clear()
        if srv is not None:
            try:
                srv.close()
                await srv.wait_closed()
            except Exception:
                pass

    async def stop(self) -> None:
        """Stop loopback server and close all pinned upstream sockets."""
        targets = list(self._targets.values())
        self._targets.clear()
        await self._close_server_only()
        if targets:
            await asyncio.gather(*(t.aclose() for t in targets), return_exceptions=True)

    async def clear_session(self, session_id: str) -> None:
        """Release all relay targets and pinned sockets belonging to `session_id`."""
        to_close: list[RelayTarget] = []
        for tok in [k for k, v in self._targets.items() if v.session_id == session_id]:
            target = self._targets.pop(tok, None)
            if target is not None:
                to_close.append(target)
        if to_close:
            await asyncio.gather(*(t.aclose() for t in to_close), return_exceptions=True)

    async def register_stream(
        self,
        *,
        session_id: str,
        url: str,
        headers: dict[str, str] | None = None,
        proxy_url: str | None = None,
        total_size: int | None = None,
        is_audio: bool = False,
        use_query_range: bool | None = None,
        chunk_size: int | None = None,
        concurrency: int | None = None,
        max_retries: int = MAX_CHUNK_RETRIES,
    ) -> str:
        """Register an upstream stream and return its `http://127.0.0.1:<port>/stream/<token>` URL."""
        port = await self.ensure_started()
        resolved_size = extract_url_clen(url) or (
            int(total_size) if total_size and int(total_size) > 0 else None
        )
        clean_proxy = (proxy_url or "").strip() or None
        query_mode = is_youtube_cdn_url(url) if use_query_range is None else bool(use_query_range)

        token = secrets.token_hex(12)
        target = RelayTarget(
            token=token,
            session_id=session_id,
            url=url,
            headers=sanitize_upstream_headers(headers),
            proxy_url=clean_proxy,
            total_size=resolved_size,
            chunk_size=chunk_size or (AUDIO_CHUNK_BYTES if is_audio else VIDEO_CHUNK_BYTES),
            concurrency=concurrency or (AUDIO_CONCURRENCY if is_audio else VIDEO_CONCURRENCY),
            use_query_range=query_mode,
            max_retries=max(1, int(max_retries)),
        )
        if target.total_size is None:
            probed = await ensure_target_total_size(target)
            if probed is None or probed <= 0:
                await target.aclose()
                return url

        self._targets[token] = target
        return f"http://127.0.0.1:{port}/stream/{token}"

    def _get_or_schedule_chunk(
        self,
        target: RelayTarget,
        start: int,
        end: int,
    ) -> asyncio.Task[bytes]:
        key = (start, end)
        cached = target.recent_chunks.get(key)
        if cached is not None:
            target.recent_chunks.move_to_end(key)
            return asyncio.create_task(self._immediate_bytes(cached))

        existing = target.inflight_chunks.get(key)
        if existing is not None and not existing.done():
            return existing

        task = asyncio.create_task(fetch_target_chunk(target, start, end))
        target.inflight_chunks[key] = task

        def _cleanup(done_task: asyncio.Task[bytes]) -> None:
            if target.inflight_chunks.get(key) is done_task:
                target.inflight_chunks.pop(key, None)
            if not done_task.cancelled():
                try:
                    done_task.exception()
                except Exception:
                    pass

        task.add_done_callback(_cleanup)
        return task

    @staticmethod
    async def _immediate_bytes(data: bytes) -> bytes:
        return data

    async def _handle_connection(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        self._active_writers.add(writer)
        scheduled_keys: list[tuple[int, int]] = []
        current_idx = 0
        try:
            raw_head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=10.0)
            if len(raw_head) > MAX_HTTP_HEADER_BYTES:
                await self._write_simple_response(writer, 431, "Request Header Fields Too Large")
                return

            lines = raw_head.decode("latin-1", errors="replace").split("\r\n")
            req_parts = lines[0].split(" ")
            if len(req_parts) < 2:
                await self._write_simple_response(writer, 400, "Bad Request")
                return

            method = req_parts[0].upper()
            path = urlsplit(req_parts[1]).path
            if method not in ("GET", "HEAD"):
                await self._write_simple_response(writer, 405, "Method Not Allowed")
                return

            prefix = "/stream/"
            if not path.startswith(prefix):
                await self._write_simple_response(writer, 404, "Not Found")
                return

            token = path[len(prefix) :].strip("/")
            target = self._targets.get(token)
            if target is None or target.closed:
                await self._write_simple_response(writer, 404, "Stream Expired")
                return

            req_headers: dict[str, str] = {}
            for line in lines[1:]:
                if ":" in line:
                    hk, hv = line.split(":", 1)
                    req_headers[hk.strip().lower()] = hv.strip()

            total_size = await ensure_target_total_size(target)
            if total_size is None or total_size <= 0:
                await self._write_simple_response(writer, 502, "Upstream Size Unavailable")
                return

            range_hdr = req_headers.get("range")
            status_code = 200
            status_text = "OK"
            start_b = 0
            end_b = total_size - 1
            extra_headers: list[str] = []

            if range_hdr:
                parsed_range = parse_byte_range(range_hdr, total_size)
                if parsed_range is None:
                    await self._write_simple_response(
                        writer,
                        416,
                        "Range Not Satisfiable",
                        extra_headers=[f"Content-Range: bytes */{total_size}"],
                    )
                    return
                start_b, end_b = parsed_range
                status_code = 206
                status_text = "Partial Content"
                extra_headers.append(f"Content-Range: bytes {start_b}-{end_b}/{total_size}")

            content_len = end_b - start_b + 1
            resp_lines = [
                f"HTTP/1.1 {status_code} {status_text}",
                "Accept-Ranges: bytes",
                "Content-Type: application/octet-stream",
                f"Content-Length: {content_len}",
                "Cache-Control: no-store",
                "Connection: close",
                *extra_headers,
                "",
                "",
            ]
            writer.write("\r\n".join(resp_lines).encode("latin-1"))
            await writer.drain()

            if method == "HEAD":
                return

            plan = build_chunk_plan(start_b, end_b, target.chunk_size)
            scheduled_keys = list(plan)
            for idx in range(len(plan)):
                current_idx = idx
                win = 1 if idx == 0 else target.concurrency
                for offset in range(win):
                    nxt = idx + offset
                    if nxt >= len(plan):
                        break
                    cs, ce = plan[nxt]
                    self._get_or_schedule_chunk(target, cs, ce)

                cur_cs, cur_ce = plan[idx]
                chunk_task = self._get_or_schedule_chunk(target, cur_cs, cur_ce)
                chunk_data = await asyncio.shield(chunk_task)
                for off in range(0, len(chunk_data), LOOPBACK_WRITE_SIZE):
                    writer.write(chunk_data[off : off + LOOPBACK_WRITE_SIZE])
                    await writer.drain()
        except (
            asyncio.IncompleteReadError,
            asyncio.TimeoutError,
            ConnectionError,
            OSError,
        ):
            target_ref = self._targets.get(token) if "token" in locals() else None
            if target_ref is not None and scheduled_keys:
                for far_key in scheduled_keys[current_idx + 1 :]:
                    far_task = target_ref.inflight_chunks.pop(far_key, None)
                    if far_task is not None and not far_task.done():
                        far_task.cancel()
            return
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("YouTubeChunkRelay stream error: %s", exc)
        finally:
            self._active_writers.discard(writer)
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    @staticmethod
    async def _write_simple_response(
        writer: asyncio.StreamWriter,
        code: int,
        reason: str,
        *,
        extra_headers: list[str] | None = None,
    ) -> None:
        lines = [
            f"HTTP/1.1 {code} {reason}",
            "Content-Length: 0",
            "Connection: close",
            *(extra_headers or []),
            "",
            "",
        ]
        writer.write("\r\n".join(lines).encode("latin-1"))
        await writer.drain()
