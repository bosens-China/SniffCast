"""Bounded TTL/LRU caches for catalog feeds, search/detail results, and poster bytes."""

from __future__ import annotations

import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Generic, TypeVar

from backend.catalog.models import CatalogSearchHistoryItem, CatalogWatchedProgress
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


class EpisodeProgressStore:
    """Bounded disk-backed store for multi-episode watched markers (max 200 series)."""

    def __init__(
        self,
        progress_file: Path | None,
        *,
        max_series: int = 200,
        max_urls_per_series: int = 300,
    ) -> None:
        self._progress_file = progress_file
        self._max_series = max(1, int(max_series))
        self._max_urls = max(1, int(max_urls_per_series))
        self._entries: OrderedDict[str, CatalogWatchedProgress] = OrderedDict()
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if self._progress_file is None or not self._progress_file.exists():
            return
        raw = read_json(self._progress_file, None)
        series_map = raw.get("series") if isinstance(raw, dict) else None
        if not isinstance(series_map, dict):
            return
        for key, item in series_map.items():
            if not isinstance(item, dict):
                continue
            try:
                entry = CatalogWatchedProgress(
                    series_key=str(item.get("series_key") or key),
                    watched_urls=[str(u) for u in (item.get("watched_urls") or []) if str(u).strip()][
                        -self._max_urls :
                    ],
                    last_episode_url=str(item.get("last_episode_url") or ""),
                    last_episode_label=str(item.get("last_episode_label") or ""),
                    updated_at=float(item.get("updated_at") or 0.0),
                )
            except Exception:
                continue
            self._entries[entry.series_key] = entry
        while len(self._entries) > self._max_series:
            self._entries.popitem(last=False)

    def _persist(self) -> None:
        if self._progress_file is None:
            return
        payload = {
            "version": 1,
            "series": {k: v.model_dump() for k, v in self._entries.items()},
        }
        write_json_atomic(self._progress_file, payload)

    def get(self, series_key: str) -> CatalogWatchedProgress:
        self._ensure_loaded()
        clean_key = (series_key or "").strip()
        if not clean_key:
            return CatalogWatchedProgress(series_key="")
        existing = self._entries.get(clean_key)
        if existing is None:
            return CatalogWatchedProgress(series_key=clean_key)
        return existing.model_copy(deep=True)

    def mark_watched(
        self, series_key: str, episode_url: str, episode_label: str = ""
    ) -> CatalogWatchedProgress:
        self._ensure_loaded()
        clean_key = (series_key or "").strip()
        clean_url = (episode_url or "").strip()
        clean_label = (episode_label or "").strip()
        if not clean_key or not clean_url:
            raise ValueError("缺少剧集标识或单集链接")

        current = self._entries.get(clean_key) or CatalogWatchedProgress(series_key=clean_key)
        urls = [u for u in current.watched_urls if u != clean_url]
        urls.append(clean_url)
        if len(urls) > self._max_urls:
            urls = urls[-self._max_urls :]

        updated = CatalogWatchedProgress(
            series_key=clean_key,
            watched_urls=urls,
            last_episode_url=clean_url,
            last_episode_label=clean_label or (current.last_episode_label if clean_url == current.last_episode_url else ""),
            updated_at=time.time(),
        )
        self._entries[clean_key] = updated
        self._entries.move_to_end(clean_key)
        while len(self._entries) > self._max_series:
            self._entries.popitem(last=False)
        self._persist()
        return updated.model_copy(deep=True)

    def unmark_watched(self, series_key: str, episode_url: str) -> CatalogWatchedProgress:
        self._ensure_loaded()
        clean_key = (series_key or "").strip()
        clean_url = (episode_url or "").strip()
        if not clean_key or not clean_url:
            raise ValueError("缺少剧集标识或单集链接")

        current = self._entries.get(clean_key)
        if current is None:
            return CatalogWatchedProgress(series_key=clean_key)

        urls = [u for u in current.watched_urls if u != clean_url]
        last_url = current.last_episode_url
        last_label = current.last_episode_label
        if last_url == clean_url:
            last_url = urls[-1] if urls else ""
            last_label = ""

        updated = CatalogWatchedProgress(
            series_key=clean_key,
            watched_urls=urls,
            last_episode_url=last_url,
            last_episode_label=last_label,
            updated_at=time.time(),
        )
        self._entries[clean_key] = updated
        self._entries.move_to_end(clean_key)
        self._persist()
        return updated.model_copy(deep=True)


class SearchHistoryStore:
    """Bounded, case-insensitive deduplicated search history persisted on the gateway."""

    def __init__(self, history_file: Path | None, *, max_items: int = 20) -> None:
        self._history_file = history_file
        self._max_items = max(1, int(max_items))
        self._items: list[CatalogSearchHistoryItem] = []
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if self._history_file is None or not self._history_file.exists():
            return
        raw = read_json(self._history_file, None)
        entries = raw.get("items") if isinstance(raw, dict) else raw
        if not isinstance(entries, list):
            return
        seen: set[str] = set()
        loaded: list[CatalogSearchHistoryItem] = []
        for item in entries:
            if not isinstance(item, dict):
                continue
            q = str(item.get("query") or "").strip()
            if not q or len(q) > 120:
                continue
            key = q.lower()
            if key in seen:
                continue
            seen.add(key)
            loaded.append(CatalogSearchHistoryItem(query=q, updated_at=float(item.get("updated_at") or 0.0)))
            if len(loaded) >= self._max_items:
                break
        self._items = loaded

    def _persist(self) -> None:
        if self._history_file is None:
            return
        payload = {"version": 1, "items": [it.model_dump() for it in self._items]}
        write_json_atomic(self._history_file, payload)

    def list_items(self) -> list[CatalogSearchHistoryItem]:
        self._ensure_loaded()
        return [it.model_copy(deep=True) for it in self._items]

    def record(self, query: str) -> list[CatalogSearchHistoryItem]:
        self._ensure_loaded()
        clean = (query or "").strip()
        if not clean or len(clean) > 120:
            return self.list_items()
        lower = clean.lower()
        self._items = [it for it in self._items if it.query.lower() != lower]
        self._items.insert(0, CatalogSearchHistoryItem(query=clean, updated_at=time.time()))
        if len(self._items) > self._max_items:
            self._items = self._items[: self._max_items]
        self._persist()
        return self.list_items()

    def delete(self, query: str | None = None) -> list[CatalogSearchHistoryItem]:
        self._ensure_loaded()
        clean = (query or "").strip()
        if not clean:
            self._items = []
        else:
            lower = clean.lower()
            self._items = [it for it in self._items if it.query.lower() != lower]
        self._persist()
        return self.list_items()
