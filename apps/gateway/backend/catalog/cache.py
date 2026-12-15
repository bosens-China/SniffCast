"""Bounded TTL/LRU caches for catalog feeds, search/detail results, and poster bytes."""

from __future__ import annotations

import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Generic, TypeVar

from backend.core.storage import read_json, write_json_atomic

T = TypeVar("T")


class TtlLruCache(Generic[T]):
    """Bounded in-memory LRU cache with monotonic TTL expiration."""

    def __init__(self, *, max_items: int = 64, ttl_sec: float = 600.0) -> None:
        self._max_items = max(1, int(max_items))
        self._ttl_sec = max(1.0, float(ttl_sec))
        self._entries: OrderedDict[str, tuple[float, T]] = OrderedDict()

    def get(self, key: str) -> T | None:
        now = time.monotonic()
        entry = self._entries.get(key)
        if entry is None:
            return None
        if entry[0] <= now:
            self._entries.pop(key, None)
            return None
        self._entries.move_to_end(key)
        return entry[1]

    def set(self, key: str, value: T) -> None:
        now = time.monotonic()
        self._prune_expired(now)
        self._entries[key] = (now + self._ttl_sec, value)
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_items:
            self._entries.popitem(last=False)

    def _prune_expired(self, now: float) -> None:
        expired = [k for k, (exp, _) in self._entries.items() if exp <= now]
        for key in expired:
            self._entries.pop(key, None)


class PosterLruCache:
    """Bounded in-memory poster cache capped by both item count and total byte size."""

    def __init__(
        self,
        *,
        max_items: int = 128,
        max_bytes: int = 32 * 1024 * 1024,
        ttl_sec: float = 1800.0,
    ) -> None:
        self._max_items = max(1, int(max_items))
        self._max_bytes = max(1024 * 1024, int(max_bytes))
        self._ttl_sec = max(1.0, float(ttl_sec))
        self._entries: OrderedDict[str, tuple[float, bytes, str]] = OrderedDict()
        self._total_bytes = 0

    def get(self, key: str) -> tuple[bytes, str] | None:
        now = time.monotonic()
        entry = self._entries.get(key)
        if entry is None:
            return None
        if entry[0] <= now:
            self._remove(key)
            return None
        self._entries.move_to_end(key)
        return entry[1], entry[2]

    def set(self, key: str, data: bytes, content_type: str) -> None:
        if len(data) > self._max_bytes:
            return
        now = time.monotonic()
        expired = [k for k, (exp, _, _) in self._entries.items() if exp <= now]
        for k in expired:
            self._remove(k)
        if key in self._entries:
            self._remove(key)
        self._entries[key] = (now + self._ttl_sec, data, content_type)
        self._entries.move_to_end(key)
        self._total_bytes += len(data)
        while len(self._entries) > self._max_items or self._total_bytes > self._max_bytes:
            oldest_key = next(iter(self._entries))
            self._remove(oldest_key)

    def _remove(self, key: str) -> None:
        removed = self._entries.pop(key, None)
        if removed is not None:
            self._total_bytes = max(0, self._total_bytes - len(removed[1]))


class FeedDiskCache:
    """Bounded feed cache backed by JSON disk persistence."""

    def __init__(
        self,
        cache_file: Path | None,
        *,
        max_items: int = 64,
        ttl_sec: float = 6 * 3600.0,
    ) -> None:
        self._cache_file = cache_file
        self._max_items = max(1, int(max_items))
        self._ttl_sec = max(1.0, float(ttl_sec))
        self._entries: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if self._cache_file is None or not self._cache_file.exists():
            return
        raw = read_json(self._cache_file, None)
        entries = raw.get("feeds") if isinstance(raw, dict) else None
        if not isinstance(entries, dict):
            return
        now = time.time()
        for key, item in entries.items():
            if not isinstance(item, dict):
                continue
            expires = float(item.get("expires_at") or 0.0)
            payload = item.get("payload")
            if expires > now and isinstance(payload, dict):
                self._entries[str(key)] = (expires, payload)
        while len(self._entries) > self._max_items:
            self._entries.popitem(last=False)

    def get(self, key: str, *, allow_stale: bool = False) -> dict[str, Any] | None:
        self._ensure_loaded()
        entry = self._entries.get(key)
        if entry is None:
            return None
        if not allow_stale and entry[0] <= time.time():
            return None
        self._entries.move_to_end(key)
        return entry[1]

    def set(self, key: str, payload: dict[str, Any]) -> None:
        self._ensure_loaded()
        now = time.time()
        self._entries[key] = (now + self._ttl_sec, payload)
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_items:
            self._entries.popitem(last=False)
        if self._cache_file is None:
            return
        feeds = {
            k: {"expires_at": exp, "payload": val}
            for k, (exp, val) in self._entries.items()
            if exp > now
        }
        write_json_atomic(self._cache_file, {"version": 1, "feeds": feeds})
