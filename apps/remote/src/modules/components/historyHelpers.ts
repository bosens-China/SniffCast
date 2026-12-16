const SOURCE_TYPE_LABELS: Record<string, string> = {
  youtube: "YouTube",
  magnet: "磁力",
  proxy: "网页流",
  sniff_blob: "网页视频",
  sniff_direct: "网页视频",
  direct: "直链",
  test: "联调测试",
};

/** Route external http(s) cover URLs through the gateway poster proxy so LAN phones never hit broken hosts. */
export function resolveHistoryPosterSrc(rawUrl?: string | null): string | null {
  const cleaned = (rawUrl || "").trim();
  if (!cleaned) return null;
  if (cleaned.startsWith("/api/catalog/poster?")) {
    return cleaned;
  }
  if (/^https?:\/\//i.test(cleaned)) {
    return `/api/catalog/poster?url=${encodeURIComponent(cleaned)}`;
  }
  return null;
}

/** Human-readable Chinese label for a playback history source_type. */
export function formatHistorySourceLabel(sourceType?: string | null): string {
  const key = (sourceType || "").trim().toLowerCase();
  return SOURCE_TYPE_LABELS[key] ?? (key || "直链");
}

/** Compute playback progress percentage clamped to [0, 100]. */
export function computeHistoryProgressPct(
  position: number,
  duration: number
): number {
  if (!Number.isFinite(position) || !Number.isFinite(duration)) return 0;
  if (duration <= 0 || position <= 0) return 0;
  return Math.max(2, Math.min(100, Math.round((position / duration) * 100)));
}
