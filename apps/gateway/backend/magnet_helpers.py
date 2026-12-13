"""Magnet URI parsing, episode sorting, subtitle matching, and session models."""

from __future__ import annotations

import base64
import re
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import parse_qsl, quote, unquote, urlparse

from backend.config import DATA_DIR
from backend.magnet_models import (
    CachedTorrentMeta,
    CastMagnetRequest,
    InspectMagnetRequest,
    MuxSession,
    SubtitleMode,
)
from backend.magnet_subtitles import (
    _LANG_PATTERNS,
    _LANG_TO_ISO3,
    _is_companion_subtitle_dir,
    _normalize_stem,
    _parent_dir,
    _subtitle_preference_key,
    detect_subtitle_language,
    filter_and_match_torrent_files,
    match_subtitles_for_video,
)

BACKEND_DIR = Path(__file__).resolve().parent
TORRSERVER_BIN = BACKEND_DIR / "bin" / "TorrServer.exe"
TORRSERVER_DATA_DIR = DATA_DIR / "torrserver"
TORRSERVER_SUBS_DIR = TORRSERVER_DATA_DIR / "subs"

MIN_VIDEO_SIZE_BYTES = 50 * 1024 * 1024  # 50 MiB junk filter threshold

VIDEO_EXTENSIONS = frozenset(
    {
        ".mp4",
        ".mkv",
        ".avi",
        ".mov",
        ".m4v",
        ".webm",
        ".ts",
        ".m2ts",
        ".flv",
        ".wmv",
        ".rmvb",
        ".mpg",
        ".mpeg",
    }
)

SUBTITLE_EXTENSIONS = frozenset({".srt", ".ass", ".ssa", ".vtt"})

# Curated reliable public BitTorrent trackers for fast magnet metadata & peer discovery
CURATED_TRACKERS: tuple[str, ...] = (
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.stealth.si:80/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "udp://exodus.desync.com:6969/announce",
    "udp://tracker.tiny-vps.com:6969/announce",
    "udp://open.demonii.com:1337/announce",
    "udp://tracker.openbittorrent.com:6969/announce",
    "udp://explodie.org:6969/announce",
    "udp://tracker.moeking.me:6969/announce",
    "udp://tracker.dler.org:6969/announce",
    "http://tracker.opentrackr.org:1337/announce",
    "https://tracker.tamersunion.org:443/announce",
    "https://tracker.gbitt.info:443/announce",
    "http://bt1.archive.org:6969/announce",
)

_BTIH_HEX_RE = re.compile(r"xt=urn:btih:([0-9a-fA-F]{40})(?:&|#|$)", re.IGNORECASE)
_BTIH_B32_RE = re.compile(r"xt=urn:btih:([A-Z2-7]{32})(?:&|#|$)", re.IGNORECASE)

# Episode detection regexes (ordered by specificity)
_SEASON_EP_RE = re.compile(
    r"(?:^|[\s._\-\[\(\\/])(?:S(\d{1,3})[\s._\-]?E(\d{1,4})|(\d{1,2})x(\d{1,4}))(?=$|[\s._\-\]\)\.v\\/])",
    re.IGNORECASE,
)
_EP_ONLY_RE = re.compile(
    r"(?:^|[\s._\-\[\(\\/])(?:EP|Episode|E)[\s._\-]?(\d{1,4})(?=$|[\s._\-\]\)\.v\\/])",
    re.IGNORECASE,
)
_CN_EP_RE = re.compile(r"第\s*(\d{1,4})\s*[集话話期回]")
_NATURAL_NUM_RE = re.compile(r"(\d+)")


# ---------- Pure Helper Functions ----------


def extract_info_hash(magnet_uri: str) -> str:
    """Extract normalized 40-char lowercase hex BitTorrent v1 infohash from a magnet URI."""
    raw = magnet_uri.strip()
    m_hex = _BTIH_HEX_RE.search(raw)
    if m_hex:
        return m_hex.group(1).lower()
    m_b32 = _BTIH_B32_RE.search(raw)
    if m_b32:
        try:
            decoded = base64.b32decode(m_b32.group(1).upper())
            if len(decoded) == 20:
                return decoded.hex().lower()
        except Exception as exc:
            raise ValueError(f"无效的 Base32 磁力 InfoHash: {exc}") from exc
    raise ValueError("无效的磁力链接：未找到 btih InfoHash")


def extract_display_name(magnet_uri: str) -> str:
    """Extract human-readable display name (`dn=`) from a magnet URI, or empty string."""
    parsed = urlparse(magnet_uri.strip())
    for key, val in parse_qsl(parsed.query, keep_blank_values=False):
        if key.lower() == "dn" and val.strip():
            return unquote(val.strip())
    return ""


def augment_magnet_trackers(
    magnet_uri: str,
    trackers: Sequence[str] | None = None,
) -> str:
    """Append curated public trackers to a magnet URI without duplicating existing `tr=` entries."""
    raw = magnet_uri.strip()
    if not raw.lower().startswith("magnet:?"):
        raise ValueError("仅支持 magnet:? 开头的磁力链接")
    # Validate hash presence
    extract_info_hash(raw)

    parsed = urlparse(raw)
    existing_trackers: set[str] = set()
    for key, val in parse_qsl(parsed.query, keep_blank_values=False):
        if key.lower() == "tr" and val.strip():
            existing_trackers.add(unquote(val.strip()).rstrip("/").lower())

    extra = trackers if trackers is not None else CURATED_TRACKERS
    additions: list[str] = []
    for tr in extra:
        cleaned = tr.strip()
        if not cleaned:
            continue
        norm = cleaned.rstrip("/").lower()
        if norm not in existing_trackers:
            existing_trackers.add(norm)
            additions.append(f"tr={quote(cleaned, safe='')}")

    if not additions:
        return raw
    sep = "" if raw.endswith(("?", "&")) else "&"
    return f"{raw}{sep}{'&'.join(additions)}"


def is_video_file(path: str) -> bool:
    ext = Path(path.replace("\\", "/")).suffix.lower()
    return ext in VIDEO_EXTENSIONS


def is_subtitle_file(path: str) -> bool:
    ext = Path(path.replace("\\", "/")).suffix.lower()
    return ext in SUBTITLE_EXTENSIONS


def natural_sort_key(text: str) -> list[tuple[int, int | str]]:
    """Tokenize text so numeric segments sort naturally (2 before 10)."""
    tokens: list[tuple[int, int | str]] = []
    for part in _NATURAL_NUM_RE.split(text):
        if not part:
            continue
        if part.isdigit():
            tokens.append((0, int(part)))
        else:
            tokens.append((1, part.lower()))
    return tokens


def extract_episode_code(path: str) -> tuple[int, int] | None:
    """Extract (season, episode) tuple from a media/subtitle filename if present."""
    name = Path(path.replace("\\", "/")).name
    m = _SEASON_EP_RE.search(name)
    if m:
        if m.group(1) is not None and m.group(2) is not None:
            return (int(m.group(1)), int(m.group(2)))
        if m.group(3) is not None and m.group(4) is not None:
            return (int(m.group(3)), int(m.group(4)))

    m_ep = _EP_ONLY_RE.search(name)
    if m_ep:
        return (1, int(m_ep.group(1)))

    m_cn = _CN_EP_RE.search(name)
    if m_cn:
        return (1, int(m_cn.group(1)))

    return None


def episode_sort_key(path: str) -> tuple[int, int, int, list[tuple[int, int | str]]]:
    """Sort key putting recognized episodes in natural season/episode order, then natural path."""
    ep = extract_episode_code(path)
    nat = natural_sort_key(path.replace("\\", "/"))
    if ep is not None:
        return (0, ep[0], ep[1], nat)
    return (1, 0, 0, nat)


def _match_subtitles_for_video(
    video_path: str,
    all_subtitles: list[dict[str, Any]],
    total_videos: int,
) -> list[dict[str, Any]]:
    return match_subtitles_for_video(video_path, all_subtitles, total_videos, extract_episode_code)


def filter_and_match_files(
    file_stats: Sequence[dict[str, Any]],
    min_video_bytes: int = MIN_VIDEO_SIZE_BYTES,
) -> list[dict[str, Any]]:
    """Filter junk (<50MB) & non-video files, natural-sort episodes, and attach companion subtitles."""
    return filter_and_match_torrent_files(
        file_stats,
        min_video_bytes=min_video_bytes,
        is_video_fn=is_video_file,
        is_subtitle_fn=is_subtitle_file,
        episode_sort_fn=episode_sort_key,
        extract_episode_fn=extract_episode_code,
    )


def build_torrserver_stream_url(
    base_url: str,
    info_hash: str,
    file_index: int,
    filename: str = "",
) -> str:
    """Construct TorrServer `/stream/<filename>?link=<hash>&index=<id>&play` URL."""
    base = base_url.rstrip("/")
    safe_name = quote(Path(filename.replace("\\", "/")).name or f"file_{file_index}.mkv")
    return f"{base}/stream/{safe_name}?link={info_hash.lower()}&index={file_index}&play"
