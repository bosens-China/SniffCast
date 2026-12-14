"""Re-exports for HLS, magnet, media filtering, and cast dispatch helpers."""

from backend.sniff.providers.helpers.dispatch import (
    cast_job_media,
    media_title_from_url,
    populate_direct_media_job,
    populate_youtube_job,
)
from backend.sniff.providers.helpers.hls import (
    MAX_CACHED_MANIFEST_CHARS,
    MIN_HLS_AD_DURATION_SEC,
    infer_resolution_from_url,
    parse_hls_attributes,
    parse_m3u8_manifest,
)
from backend.sniff.providers.helpers.magnet import (
    dedupe_magnets,
    extract_magnets_from_text,
    extract_size_from_magnet_label,
    format_bytes,
    is_valid_btih_hash,
    parse_magnet_uri,
)
from backend.sniff.providers.helpers.media import (
    MIN_DIRECT_VIDEO_BYTES,
    build_captured_media_item,
    detect_media_format,
    extract_private_headers,
    is_ad_media_url,
    is_youtube_host,
    merge_sniffed_media,
    parse_content_range_total,
    redact_public_headers,
    should_capture_media_request,
)

__all__ = [
    "MAX_CACHED_MANIFEST_CHARS",
    "MIN_DIRECT_VIDEO_BYTES",
    "MIN_HLS_AD_DURATION_SEC",
    "build_captured_media_item",
    "cast_job_media",
    "dedupe_magnets",
    "detect_media_format",
    "extract_magnets_from_text",
    "extract_private_headers",
    "extract_size_from_magnet_label",
    "format_bytes",
    "infer_resolution_from_url",
    "is_ad_media_url",
    "is_valid_btih_hash",
    "is_youtube_host",
    "media_title_from_url",
    "merge_sniffed_media",
    "parse_content_range_total",
    "parse_hls_attributes",
    "parse_m3u8_manifest",
    "parse_magnet_uri",
    "populate_direct_media_job",
    "populate_youtube_job",
    "redact_public_headers",
    "should_capture_media_request",
]
