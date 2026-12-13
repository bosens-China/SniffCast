"""SponsorBlock segment parsing and active-interval matching helpers."""

from __future__ import annotations

from typing import Any

from backend.youtube.models import SponsorSegment


def parse_sponsorblock_segments(raw_data: Any) -> list[SponsorSegment]:
    """Parse SponsorBlock API JSON payload into sorted SponsorSegment items."""
    if not isinstance(raw_data, list):
        return []

    segments: list[SponsorSegment] = []
    for item in raw_data:
        if not isinstance(item, dict):
            continue
        action_type = str(item.get("actionType") or "skip").lower()
        if action_type != "skip":
            continue
        seg = item.get("segment")
        if not isinstance(seg, (list, tuple)) or len(seg) < 2:
            continue
        try:
            start = float(seg[0])
            end = float(seg[1])
        except (TypeError, ValueError):
            continue
        if start < 0.0 or end <= start:
            continue
        segments.append(
            SponsorSegment(
                start=start,
                end=end,
                category=str(item.get("category") or "sponsor"),
                uuid=str(item.get("UUID") or item.get("uuid") or ""),
                action_type=action_type,
            )
        )

    segments.sort(key=lambda s: (s.start, s.end))
    return segments


def find_matching_sponsor_segment(
    position: float,
    segments: list[SponsorSegment],
    skipped_keys: set[str] | None = None,
    margin: float = 0.25,
) -> SponsorSegment | None:
    """Return the active SponsorBlock segment containing `position`, if not already skipped."""
    skipped = skipped_keys or set()
    for seg in segments:
        if seg.key in skipped:
            continue
        effective_end = max(seg.start, seg.end - margin)
        if seg.start <= position < effective_end:
            return seg
    return None
