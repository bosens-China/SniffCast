"""Magnet subtitle language detection, companion matching, and torrent file filtering."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Sequence

_LANG_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "zh-CN",
        re.compile(
            r"(?:^|[\s._\-\[\(])(zh[-_]?cn|zh[-_]?hans|chs|sc|gb|简体|简中|简英|简日|双语)(?=$|[\s._\-\]\)\.])",
            re.IGNORECASE,
        ),
    ),
    (
        "zh-TW",
        re.compile(
            r"(?:^|[\s._\-\[\(])(zh[-_]?tw|zh[-_]?hk|zh[-_]?hant|cht|tc|big5|繁体|繁中|繁英|繁日)(?=$|[\s._\-\]\)\.])",
            re.IGNORECASE,
        ),
    ),
    (
        "zh",
        re.compile(
            r"(?:^|[\s._\-\[\(])(zh|chi|zho|chinese|cn|中文|中字|国语)(?=$|[\s._\-\]\)\.])",
            re.IGNORECASE,
        ),
    ),
    (
        "en",
        re.compile(
            r"(?:^|[\s._\-\[\(])(en|eng|english|英文|英语)(?=$|[\s._\-\]\)\.])",
            re.IGNORECASE,
        ),
    ),
    (
        "ja",
        re.compile(
            r"(?:^|[\s._\-\[\(])(ja|jp|jpn|japanese|日文|日语)(?=$|[\s._\-\]\)\.])",
            re.IGNORECASE,
        ),
    ),
    (
        "ko",
        re.compile(
            r"(?:^|[\s._\-\[\(])(ko|kr|kor|korean|韩文|韩语)(?=$|[\s._\-\]\)\.])",
            re.IGNORECASE,
        ),
    ),
)

_LANG_TO_ISO3 = {
    "zh-CN": "chi",
    "zh-TW": "chi",
    "zh": "chi",
    "en": "eng",
    "ja": "jpn",
    "ko": "kor",
}


def detect_subtitle_language(filename: str) -> str | None:
    """Infer subtitle language tag from filename tokens."""
    stem = Path(filename.replace("\\", "/")).stem
    for lang, pattern in _LANG_PATTERNS:
        if pattern.search(stem):
            return lang
    return None


def _subtitle_preference_key(track: dict[str, Any]) -> tuple[int, int, str]:
    """Rank subtitles so Chinese + SRT appear first for seamless DLNA playback."""
    lang = (track.get("lang") or "").lower()
    if lang == "zh-cn":
        lang_rank = 0
    elif lang == "zh":
        lang_rank = 1
    elif lang == "zh-tw":
        lang_rank = 2
    elif lang == "en":
        lang_rank = 3
    else:
        lang_rank = 4

    ext = Path(str(track.get("name") or "")).suffix.lower()
    ext_rank = 0 if ext == ".srt" else (1 if ext in (".ass", ".ssa") else 2)
    return (lang_rank, ext_rank, str(track.get("name") or "").lower())


def _normalize_stem(path: str) -> str:
    return Path(path.replace("\\", "/")).stem.lower()


def _parent_dir(path: str) -> str:
    parts = path.replace("\\", "/").split("/")
    return "/".join(parts[:-1]).lower()


def _is_companion_subtitle_dir(video_dir: str, sub_dir: str) -> bool:
    """Check if subtitle sits in the same dir or a nested Subs/Subtitles directory."""
    if sub_dir == video_dir:
        return True
    if video_dir:
        prefix = video_dir + "/"
        if sub_dir.startswith(prefix):
            rel = sub_dir[len(prefix) :]
            first = rel.split("/", 1)[0]
            return first in ("subs", "sub", "subtitle", "subtitles", "字幕")
    else:
        first = sub_dir.split("/", 1)[0]
        return first in ("subs", "sub", "subtitle", "subtitles", "字幕")
    return False


def match_subtitles_for_video(
    video_path: str,
    all_subtitles: list[dict[str, Any]],
    total_videos: int,
    extract_episode_fn: Callable[[str], tuple[int, int] | None],
) -> list[dict[str, Any]]:
    """Find companion external subtitle files inside the torrent matching a given video file."""
    if not all_subtitles:
        return []

    v_norm = video_path.replace("\\", "/")
    v_stem = _normalize_stem(v_norm)
    v_dir = _parent_dir(v_norm)
    v_ep = extract_episode_fn(v_norm)

    scored: list[tuple[int, dict[str, Any]]] = []
    for sub in all_subtitles:
        s_norm = str(sub["path"]).replace("\\", "/")
        s_stem = _normalize_stem(s_norm)
        s_dir = _parent_dir(s_norm)
        s_ep = extract_episode_fn(s_norm)
        in_companion_dir = _is_companion_subtitle_dir(v_dir, s_dir)

        score: int | None = None
        if s_stem == v_stem and in_companion_dir:
            score = 0
        elif (
            in_companion_dir
            and len(v_stem) >= 4
            and (
                s_stem.startswith(v_stem + ".")
                or s_stem.startswith(v_stem + "_")
                or s_stem.startswith(v_stem + "-")
            )
        ):
            score = 1
        elif v_ep is not None and s_ep is not None and v_ep == s_ep:
            score = 2 if in_companion_dir else 3
        elif total_videos == 1 and in_companion_dir:
            score = 4
        elif total_videos == 1:
            score = 5

        if score is not None:
            name = Path(s_norm).name
            lang = detect_subtitle_language(name)
            track: dict[str, Any] = {
                "id": f"ext:{sub['id']}",
                "name": name,
                "kind": "external",
            }
            if lang:
                track["lang"] = lang
            scored.append((score, track))

    scored.sort(key=lambda item: (item[0], _subtitle_preference_key(item[1])))
    return [item[1] for item in scored]


def filter_and_match_torrent_files(
    file_stats: Sequence[dict[str, Any]],
    *,
    min_video_bytes: int,
    is_video_fn: Callable[[str], bool],
    is_subtitle_fn: Callable[[str], bool],
    episode_sort_fn: Callable[[str], Any],
    extract_episode_fn: Callable[[str], tuple[int, int] | None],
) -> list[dict[str, Any]]:
    """Filter junk & non-video files, natural-sort episodes, and attach companion subtitles."""
    videos: list[dict[str, Any]] = []
    subtitles: list[dict[str, Any]] = []

    for entry in file_stats:
        raw_path = str(entry.get("path") or "").strip()
        if not raw_path:
            continue
        file_id = int(entry.get("id", 0))
        length = int(entry.get("length", 0) or 0)

        if is_subtitle_fn(raw_path):
            subtitles.append({"id": file_id, "path": raw_path, "length": length})
        elif is_video_fn(raw_path) and length >= min_video_bytes:
            videos.append({"id": file_id, "path": raw_path, "length": length})

    videos.sort(key=lambda v: episode_sort_fn(v["path"]))

    total_videos = len(videos)
    result: list[dict[str, Any]] = []
    for vid in videos:
        norm_path = vid["path"].replace("\\", "/")
        matched_subs = match_subtitles_for_video(
            norm_path, subtitles, total_videos, extract_episode_fn
        )
        item: dict[str, Any] = {
            "index": vid["id"],
            "name": Path(norm_path).name,
            "path": norm_path,
            "sizeBytes": vid["length"],
        }
        if matched_subs:
            item["subtitles"] = matched_subs
        result.append(item)
    return result
