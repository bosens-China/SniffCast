"""Magnet URI parsing, size extraction, and deduplication helpers."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, unquote

_HEX_INFOHASH_RE = re.compile(r"^[a-fA-F0-9]{40}$")
_BASE32_INFOHASH_RE = re.compile(r"^[a-zA-Z2-7]{32}$")
_BRACKETED_SIZE_RE = re.compile(
    r"[\[\u3010(\uff08]\s*(\d+(?:\.\d+)?)\s*(TiB|GiB|MiB|TB|GB|MB|T|G|M)\s*[\]\u3011)\uff09]",
    re.IGNORECASE,
)
_EXPLICIT_SIZE_RE = re.compile(
    r"(?:^|[\s\-_.,|/:])(\d+(?:\.\d+)?)\s*(TiB|GiB|MiB|TB|GB|MB)(?=$|[\s\-_.,|/:\]\u3011)\uff09])",
    re.IGNORECASE,
)
_MAGNET_TEXT_RE = re.compile(r"magnet:\?[^\s\"'<>`()\[\]{}]+", re.IGNORECASE)
_MAGNET_FALLBACK_BTIH_RE = re.compile(
    r"(?:[?&]|^)xt=urn(?:%3a|:)btih(?:%3a|:)([a-zA-Z0-9]{32,40})(?=&|$)",
    re.IGNORECASE,
)


def format_bytes(num_bytes: int | float | None) -> str:
    if num_bytes is None or num_bytes <= 0:
        return ""
    units = ("B", "KB", "MB", "GB", "TB")
    val = float(num_bytes)
    idx = 0
    while val >= 1024.0 and idx < len(units) - 1:
        val /= 1024.0
        idx += 1
    return f"{val:.0f} {units[idx]}" if (val >= 100 or idx == 0) else f"{val:.1f} {units[idx]}"


def extract_size_from_magnet_label(label: str) -> str | None:
    if not label:
        return None
    m = _BRACKETED_SIZE_RE.search(label) or _EXPLICIT_SIZE_RE.search(label)
    if not m:
        return None
    try:
        num = float(m.group(1))
    except ValueError:
        return None
    if num <= 0 or num >= 100_000:
        return None
    raw_unit = m.group(2).upper()
    unit = "TB" if raw_unit.startswith("T") else ("GB" if raw_unit.startswith("G") else "MB")
    return f"{m.group(1)} {unit}"


def is_valid_btih_hash(raw_hash: str) -> bool:
    return bool(_HEX_INFOHASH_RE.match(raw_hash) or _BASE32_INFOHASH_RE.match(raw_hash))


def parse_magnet_uri(magnet_uri: str, source: str = "page") -> dict[str, Any] | None:
    trimmed = (magnet_uri or "").strip()
    if not trimmed.lower().startswith("magnet:?"):
        return None

    query = trimmed[len("magnet:?") :]
    params = parse_qs(query, keep_blank_values=False)

    raw_hash = ""
    for xt in params.get("xt", []):
        m = re.match(r"^urn:btih:([a-zA-Z0-9]+)$", xt.strip(), re.IGNORECASE)
        if m and is_valid_btih_hash(m.group(1)):
            raw_hash = m.group(1)
            break

    if not raw_hash:
        fb = _MAGNET_FALLBACK_BTIH_RE.search(trimmed)
        if fb and is_valid_btih_hash(fb.group(1)):
            raw_hash = fb.group(1)

    if not raw_hash:
        return None

    info_hash = raw_hash.upper()
    dn_vals = params.get("dn", [])
    display_name = re.sub(r"\s+", " ", unquote(dn_vals[0])).strip() if dn_vals else ""
    if not display_name:
        display_name = f"磁力资源 {info_hash[:8]}"

    size_text: str | None = None
    xl_vals = params.get("xl", [])
    if xl_vals and xl_vals[0].strip().isdigit():
        xl_bytes = int(xl_vals[0].strip())
        if xl_bytes > 0:
            size_text = format_bytes(xl_bytes) or None
    if not size_text:
        size_text = extract_size_from_magnet_label(display_name)

    return {
        "id": f"mag_{info_hash}",
        "magnetUri": trimmed,
        "infoHash": info_hash,
        "displayName": display_name,
        "sizeText": size_text,
        "source": "manual" if source == "manual" else "page",
    }


def _is_default_magnet_name(name: str, info_hash: str) -> bool:
    return name.strip() == f"磁力资源 {info_hash[:8]}"


def dedupe_magnets(magnets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_hash: dict[str, dict[str, Any]] = {}
    for item in magnets:
        info_hash = str(item.get("infoHash") or "").upper()
        if not info_hash:
            continue
        norm = {**item, "infoHash": info_hash, "id": f"mag_{info_hash}"}
        existing = by_hash.get(info_hash)
        if existing is None:
            by_hash[info_hash] = norm
            continue
        existing_default = _is_default_magnet_name(str(existing.get("displayName") or ""), info_hash)
        incoming_default = _is_default_magnet_name(str(norm.get("displayName") or ""), info_hash)
        by_hash[info_hash] = {
            **existing,
            "displayName": norm["displayName"] if (existing_default and not incoming_default) else existing["displayName"],
            "sizeText": existing.get("sizeText") or norm.get("sizeText"),
            "magnetUri": norm["magnetUri"] if len(norm["magnetUri"]) > len(existing["magnetUri"]) else existing["magnetUri"],
        }
    return list(by_hash.values())


def extract_magnets_from_text(text: str) -> list[dict[str, Any]]:
    if not text or "magnet:?" not in text.lower():
        return []
    found: list[dict[str, Any]] = []
    for raw in _MAGNET_TEXT_RE.findall(text):
        cleaned = raw.rstrip(".,;:!?")
        parsed = parse_magnet_uri(cleaned, source="page")
        if parsed is not None:
            found.append(parsed)
    return dedupe_magnets(found)
