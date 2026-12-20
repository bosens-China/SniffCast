"""Gateway filesystem layout, atomic JSON persistence, device state and playback history."""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

BACKEND_DIR = Path(__file__).resolve().parents[1]
BASE_DIR = BACKEND_DIR.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

STATE_FILE = DATA_DIR / "state.json"
HISTORY_FILE = DATA_DIR / "history.json"
MAX_HISTORY_ITEMS = 50


def read_json(path: Path, default: Any) -> Any:
    """Read a JSON file, returning `default` when missing or unreadable."""
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def normalize_history_poster_url(raw_url: str | None) -> str | None:
    """Normalize a cover/poster URL so remote images always load via the safe gateway proxy."""
    cleaned = (raw_url or "").strip()
    if not cleaned:
        return None
    if cleaned.startswith("/api/catalog/poster?"):
        return cleaned
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
        return f"/api/catalog/poster?url={quote(cleaned, safe='')}"
    return None


def _extract_youtube_id(raw_url: str | None) -> str:
    cleaned = (raw_url or "").strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    host = (parsed.hostname or "").lower()
    if "youtu.be" in host:
        return parsed.path.lstrip("/").split("/", 1)[0]
    if "youtube.com" in host:
        vid = (parse_qs(parsed.query).get("v") or [""])[0].strip()
        if vid:
            return vid
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live"):
            return parts[1]
    return ""


def _history_identity_key(item: dict[str, Any]) -> str:
    source_type = str(item.get("source_type") or "").strip().lower()
    raw_extra = item.get("extra")
    extra: dict[str, Any] = raw_extra if isinstance(raw_extra, dict) else {}
    url = str(item.get("url") or "").strip()

    raw_cc = item.get("catalog_context") or extra.get("catalog_context")
    if isinstance(raw_cc, dict):
        series_key = str(raw_cc.get("series_key") or "").strip()
        detail_url = str(raw_cc.get("detail_url") or "").strip()
        episode_url = str(raw_cc.get("episode_url") or "").strip()
        episode_label = str(raw_cc.get("episode_label") or "").strip()
        base_key = (
            f"series:{series_key}"
            if series_key
            else (f"detail:{detail_url}" if detail_url else "")
        )
        if base_key:
            if episode_url:
                return f"{base_key}:ep:{episode_url}"
            if episode_label:
                return f"{base_key}:label:{episode_label}"
            return base_key

    if source_type == "library" and extra.get("library_id"):
        return f"library:{extra['library_id']}"
    if source_type == "upload" and extra.get("upload_id"):
        return f"upload:{extra['upload_id']}"
    if source_type == "youtube":
        vid = (
            str(extra.get("video_id") or "").strip()
            or _extract_youtube_id(str(extra.get("youtube_url") or ""))
            or _extract_youtube_id(str(extra.get("upstream_url") or ""))
            or _extract_youtube_id(url)
        )
        if vid:
            return f"youtube:{vid}"

    if source_type == "magnet":
        info_hash = str(extra.get("info_hash") or "").strip().lower()
        if info_hash:
            file_index = extra.get("file_index")
            return f"magnet:{info_hash}:{'' if file_index is None else file_index}"

    upstream = str(extra.get("upstream_url") or "").strip()
    if upstream:
        return f"upstream:{upstream}"
    return f"url:{url}"


def write_json_atomic(path: Path, payload: Any) -> None:
    """Write JSON via a sibling `.tmp` file + atomic replace so readers never see partial files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


class StateStore:
    def get_last_device(self) -> dict[str, Any] | None:
        data = read_json(STATE_FILE, {})
        dev = data.get("last_device")
        return dev if isinstance(dev, dict) else None

    def save_last_device(self, device_info: dict[str, Any]) -> None:
        data = read_json(STATE_FILE, {})
        data["last_device"] = device_info
        write_json_atomic(STATE_FILE, data)

    def clear_last_device(self) -> None:
        data = read_json(STATE_FILE, {})
        if "last_device" in data:
            data.pop("last_device", None)
            write_json_atomic(STATE_FILE, data)

    def list_saved_devices(self) -> list[dict[str, Any]]:
        data = read_json(STATE_FILE, {})
        saved = data.get("saved_devices")
        if not isinstance(saved, list):
            return []
        return [item for item in saved if isinstance(item, dict) and item.get("location")]

    def upsert_saved_device(self, device_info: dict[str, Any]) -> dict[str, Any]:
        data = read_json(STATE_FILE, {})
        saved = data.get("saved_devices")
        if not isinstance(saved, list):
            saved = []
        saved = [item for item in saved if isinstance(item, dict) and item.get("location")]

        entry = {**device_info, "manual": True}
        location = entry.get("location", "")
        udn = entry.get("udn", "")

        replaced = False
        for idx, existing in enumerate(saved):
            if (location and existing.get("location") == location) or (
                udn and existing.get("udn") == udn
            ):
                saved[idx] = entry
                replaced = True
                break

        if not replaced:
            saved.append(entry)

        data["saved_devices"] = saved
        write_json_atomic(STATE_FILE, data)
        return entry

    def remove_saved_device(self, location_or_udn: str) -> bool:
        target = location_or_udn.strip()
        if not target:
            return False
        data = read_json(STATE_FILE, {})
        saved = data.get("saved_devices")
        if not isinstance(saved, list):
            return False

        new_saved = [
            item
            for item in saved
            if isinstance(item, dict)
            and item.get("location") != target
            and item.get("udn") != target
        ]
        if len(new_saved) == len(saved):
            return False

        data["saved_devices"] = new_saved
        write_json_atomic(STATE_FILE, data)
        return True

    def list_history(self) -> list[dict[str, Any]]:
        items = read_json(HISTORY_FILE, [])
        if not isinstance(items, list):
            return []
        enriched: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        for raw in items:
            if not isinstance(raw, dict):
                continue
            item = dict(raw)
            key = _history_identity_key(item)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            poster = normalize_history_poster_url(item.get("poster_url"))
            if not poster and item.get("source_type") == "youtube":
                extra = item.get("extra")
                vid = str(extra.get("video_id") or "").strip() if isinstance(extra, dict) else ""
                if vid:
                    poster = normalize_history_poster_url(f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg")
            if poster:
                item["poster_url"] = poster
            extra_obj = item.get("extra")
            if isinstance(extra_obj, dict) and isinstance(extra_obj.get("catalog_context"), dict):
                item["catalog_context"] = extra_obj["catalog_context"]
            enriched.append(item)
        return enriched

    def upsert_history(
        self,
        *,
        url: str,
        title: str,
        source_type: str = "direct",
        position: float = 0.0,
        duration: float = 0.0,
        subtitle_url: str | None = None,
        poster_url: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        items = self.list_history()
        now = int(time.time())
        norm_poster = normalize_history_poster_url(poster_url)
        candidate_key = _history_identity_key(
            {"url": url, "source_type": source_type, "extra": extra or {}}
        )
        existing_idx = next(
            (
                i
                for i, it in enumerate(items)
                if it.get("url") == url or _history_identity_key(it) == candidate_key
            ),
            None,
        )

        if existing_idx is not None:
            entry = items.pop(existing_idx)
            entry["url"] = url
            entry["title"] = title or entry.get("title") or url
            entry["source_type"] = source_type or entry.get("source_type", "direct")
            if position > 0:
                entry["position"] = round(position, 1)
            if duration > 0:
                entry["duration"] = round(duration, 1)
            if subtitle_url is not None:
                entry["subtitle_url"] = subtitle_url
            if norm_poster:
                entry["poster_url"] = norm_poster
            if extra:
                entry["extra"] = {**entry.get("extra", {}), **extra}
            entry["updated_at"] = now
        else:
            entry = {
                "id": uuid.uuid4().hex[:12],
                "url": url,
                "title": title or url,
                "source_type": source_type,
                "position": round(max(0.0, position), 1),
                "duration": round(max(0.0, duration), 1),
                "subtitle_url": subtitle_url,
                "poster_url": norm_poster,
                "extra": extra or {},
                "updated_at": now,
            }

        items.insert(0, entry)
        write_json_atomic(HISTORY_FILE, items[:MAX_HISTORY_ITEMS])
        return entry

    def update_history_progress(self, url: str, position: float, duration: float) -> None:
        if not url:
            return
        items = self.list_history()
        for item in items:
            if item.get("url") == url:
                if position >= 0:
                    item["position"] = round(position, 1)
                if duration > 0:
                    item["duration"] = round(duration, 1)
                item["updated_at"] = int(time.time())
                write_json_atomic(HISTORY_FILE, items)
                return

    def delete_history(self, item_id: str) -> bool:
        items = self.list_history()
        new_items = [it for it in items if it.get("id") != item_id]
        if len(new_items) == len(items):
            return False
        write_json_atomic(HISTORY_FILE, new_items)
        return True

    def clear_history(self) -> None:
        write_json_atomic(HISTORY_FILE, [])

    def attach_history_catalog_context(
        self, media_url: str, catalog_context: dict[str, Any]
    ) -> None:
        clean_url = (media_url or "").strip()
        if not clean_url or not catalog_context:
            return
        items = self.list_history()
        idx = next((i for i, it in enumerate(items) if it.get("url") == clean_url), None)
        if idx is None:
            return
        entry = items.pop(idx)
        raw_extra = entry.get("extra")
        extra: dict[str, Any] = dict(raw_extra) if isinstance(raw_extra, dict) else {}
        extra["catalog_context"] = dict(catalog_context)
        entry["extra"] = extra
        entry["catalog_context"] = dict(catalog_context)
        if not entry.get("poster_url") and catalog_context.get("poster_url"):
            norm = normalize_history_poster_url(str(catalog_context.get("poster_url") or ""))
            if norm:
                entry["poster_url"] = norm
        entry["updated_at"] = int(time.time())
        new_key = _history_identity_key(entry)
        deduped = [it for it in items if _history_identity_key(it) != new_key]
        deduped.insert(0, entry)
        write_json_atomic(HISTORY_FILE, deduped[:MAX_HISTORY_ITEMS])


state_store = StateStore()
