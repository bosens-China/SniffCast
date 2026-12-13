"""HTTP range serving, rotating file logging setup, and WebSocket hub."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Callable

from fastapi import HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, Response, StreamingResponse

from backend.config import DATA_DIR


def configure_gateway_logging() -> Path:
    log_dir = DATA_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "sniffcast.log"

    log_fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    if not any(isinstance(h, RotatingFileHandler) for h in root_logger.handlers):
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(log_fmt)
        root_logger.addHandler(file_handler)
    if not any(
        isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler)
        for h in root_logger.handlers
    ):
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(log_fmt)
        root_logger.addHandler(stream_handler)
    return log_file


class ConnectionManager:
    def __init__(
        self,
        get_initial_status: Callable[[], dict[str, Any]],
        enrich_status: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> None:
        self._clients: set[WebSocket] = set()
        self._get_initial_status = get_initial_status
        self._enrich_status = enrich_status

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)
        await ws.send_json(
            {"type": "status", "data": self._enrich_status(self._get_initial_status())}
        )

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def broadcast_status(self, status: dict[str, Any]) -> None:
        if not self._clients:
            return
        payload = {"type": "status", "data": self._enrich_status(status)}
        dead: list[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)


def parse_range_header(range_header: str, file_size: int) -> tuple[int, int] | None:
    if not range_header.startswith("bytes="):
        return None
    range_spec = range_header[6:].split(",")[0].strip()
    if "-" not in range_spec:
        return None
    start_str, end_str = range_spec.split("-", 1)
    try:
        if start_str == "":
            suffix_len = int(end_str)
            start = max(0, file_size - suffix_len)
            end = file_size - 1
        else:
            start = int(start_str)
            end = int(end_str) if end_str else file_size - 1
    except ValueError:
        return None
    if start < 0 or start >= file_size or end < start:
        return None
    end = min(end, file_size - 1)
    return start, end


def serve_range_file(request: Request, file_path: Path, media_type: str) -> Response:
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Media file not found")

    file_size = file_path.stat().st_size
    range_header = request.headers.get("range")
    base_headers = {
        "Accept-Ranges": "bytes",
        "transferMode.dlna.org": "Streaming",
        "contentFeatures.dlna.org": "DLNA.ORG_OP=01;DLNA.ORG_CI=0;DLNA.ORG_FLAGS=01700000000000000000000000000000",
    }

    if request.method == "HEAD":
        return Response(
            status_code=200,
            headers={**base_headers, "Content-Length": str(file_size)},
            media_type=media_type,
        )

    if not range_header:
        return FileResponse(path=file_path, media_type=media_type, headers=base_headers)

    byte_range = parse_range_header(range_header, file_size)
    if byte_range is None:
        return Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{file_size}"},
        )

    start, end = byte_range
    chunk_len = end - start + 1

    def _iter_file(path: Path, offset: int, length: int):
        with path.open("rb") as fh:
            fh.seek(offset)
            remaining = length
            while remaining > 0:
                data = fh.read(min(65536, remaining))
                if not data:
                    break
                remaining -= len(data)
                yield data

    headers = {
        **base_headers,
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Content-Length": str(chunk_len),
    }
    return StreamingResponse(
        _iter_file(file_path, start, chunk_len),
        status_code=206,
        media_type=media_type,
        headers=headers,
    )
