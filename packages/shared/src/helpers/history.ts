import type { CatalogCard, PlaybackCatalogContext } from "../catalog/types";
import type { LocalSource } from "../local/media";
import type { HistoryItem, SubtitleMode } from "../types";

function formatClock(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return "0:00";
  const total = Math.floor(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}

const SOURCE_TYPE_LABELS: Record<string, string> = {
  library: "电脑媒体库",
  upload: "临时上传",
  youtube: "YouTube",
  magnet: "磁力",
  proxy: "网页流",
  sniff_blob: "网页视频",
  sniff_direct: "网页视频",
  direct: "直链",
  test: "联调测试",
};

const VALID_SUBTITLE_MODES = new Set<SubtitleMode>([
  "auto",
  "external_soft",
  "embedded",
  "burn_in",
  "off",
]);

function readExtraString(item: HistoryItem, key: string): string {
  const raw = item.extra?.[key];
  return typeof raw === "string" ? raw.trim() : "";
}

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

/** Extract persisted catalog detail/episode page context from a history record. */
export function extractHistoryCatalogContext(
  item: HistoryItem
): PlaybackCatalogContext | null {
  const candidate =
    item.catalog_context ??
    (item.extra?.catalog_context as PlaybackCatalogContext | undefined);
  if (!candidate || typeof candidate !== "object") return null;
  const hasKey = Boolean(
    candidate.detail_url?.trim() || candidate.title?.trim() || candidate.series_key?.trim()
  );
  if (!hasKey) return null;
  return {
    ...candidate,
    title: candidate.title || item.title,
    poster_url: candidate.poster_url || item.poster_url || "",
  };
}

/** Extract the original YouTube watch URL for reliable re-casting across restarts. */
export function extractHistoryYouTubeUrl(item: HistoryItem): string | null {
  if ((item.source_type || "").toLowerCase() !== "youtube") return null;
  const explicit = readExtraString(item, "youtube_url") || readExtraString(item, "upstream_url");
  if (/^https?:\/\/(www\.)?(youtube\.com|youtu\.be)\//i.test(explicit)) {
    return explicit;
  }
  const vid = readExtraString(item, "video_id");
  if (vid) return `https://www.youtube.com/watch?v=${vid}`;
  if (/^https?:\/\/(www\.)?(youtube\.com|youtu\.be)\//i.test(item.url || "")) {
    return item.url;
  }
  return null;
}

/** Extract magnet URI & playback params for reliable re-casting across restarts. */
export function extractHistoryMagnet(
  item: HistoryItem
): { magnetUri: string; fileIndex?: number; subtitleMode: SubtitleMode } | null {
  if ((item.source_type || "").toLowerCase() !== "magnet") return null;
  const rawMagnet = readExtraString(item, "magnet_uri");
  const infoHash = readExtraString(item, "info_hash");
  const magnetUri =
    rawMagnet.startsWith("magnet:?")
      ? rawMagnet
      : infoHash
        ? `magnet:?xt=urn:btih:${infoHash}`
        : "";
  if (!magnetUri) return null;
  const rawIdx = item.extra?.file_index;
  const fileIndex =
    typeof rawIdx === "number" && Number.isInteger(rawIdx) && rawIdx >= 0
      ? rawIdx
      : undefined;
  const rawMode = readExtraString(item, "subtitle_mode") as SubtitleMode;
  const subtitleMode: SubtitleMode = VALID_SUBTITLE_MODES.has(rawMode) ? rawMode : "auto";
  return { magnetUri, fileIndex, subtitleMode };
}

/** Extract original webpage URL saved when casting via web sniff / proxy. */
export function extractHistoryPageUrl(item: HistoryItem): string | null {
  const pageUrl = readExtraString(item, "page_url");
  if (/^https?:\/\//i.test(pageUrl)) return pageUrl;
  return null;
}

export type HistoryResumePlan =
  | { kind: "local"; source: LocalSource }
  | { kind: "youtube"; url: string; title: string; posterUrl?: string }
  | {
      kind: "magnet";
      magnetUri: string;
      fileIndex?: number;
      subtitleMode: SubtitleMode;
      title: string;
      posterUrl?: string;
    }
  | {
      kind: "online";
      url: string;
      title: string;
      posterUrl?: string;
      catalogContext?: PlaybackCatalogContext | null;
    }
  | { kind: "direct" };

/** Decide the most resilient way to resume a history record (works even after gateway restart). */
export function resolveHistoryResumePlan(item: HistoryItem): HistoryResumePlan {
  if (item.source_type === "library" && typeof item.extra?.library_id === "string") {
    return { kind: "local", source: { library_id: item.extra.library_id } };
  }
  if (item.source_type === "upload" && typeof item.extra?.upload_id === "string") {
    return { kind: "local", source: { upload_id: item.extra.upload_id } };
  }
  const title = item.title || item.url;
  const posterUrl = item.poster_url || undefined;

  const ytUrl = extractHistoryYouTubeUrl(item);
  if (ytUrl) return { kind: "youtube", url: ytUrl, title, posterUrl };

  const magnet = extractHistoryMagnet(item);
  if (magnet) return { kind: "magnet", ...magnet, title, posterUrl };

  const catalogContext = extractHistoryCatalogContext(item);
  const episodeUrl = catalogContext?.episode_url?.trim();
  if (episodeUrl && /^https?:\/\//i.test(episodeUrl)) {
    return { kind: "online", url: episodeUrl, title, posterUrl, catalogContext };
  }

  const pageUrl = extractHistoryPageUrl(item);
  if (pageUrl && (item.source_type || "").toLowerCase() === "proxy") {
    return { kind: "online", url: pageUrl, title, posterUrl, catalogContext };
  }

  return { kind: "direct" };
}

/** Build a concise status subtitle for a history card, including episode label when present. */
export function formatHistoryProgressText(
  item: HistoryItem,
  compact = false
): string {
  const ctx = extractHistoryCatalogContext(item);
  const ep = ctx?.episode_label?.trim();
  const hasPos = item.position > 0;
  const posText = hasPos
    ? `${compact ? "看到" : "上次看到"} ${formatClock(item.position)}${
        item.duration > 0 ? ` / ${formatClock(item.duration)}` : ""
      }`
    : "";

  if (ep && posText) return `${ep} · ${posText}`;
  if (ep) return `${ep} · ${ctx ? "进入选集" : "点击继续投屏"}`;
  if (posText) return posText;
  return ctx ? "点击查看详情" : "点击继续投屏";
}

/** Build a synthetic CatalogCard for resuming an online/episode history record via inlineCast. */
export function buildHistoryOnlineCard(params: {
  url: string;
  title: string;
  posterUrl?: string;
  catalogContext?: PlaybackCatalogContext | null;
}): CatalogCard {
  const ctx = params.catalogContext;
  return {
    id: `history:${params.url}`,
    source: ctx?.source || "4kvm",
    title: params.title,
    poster_url: params.posterUrl || ctx?.poster_url || "",
    year: ctx?.year || "",
    rating: ctx?.rating || "",
    detail_url: params.url,
    media_kind: ctx?.media_kind || "movie",
    badge: ctx?.badge || "",
  };
}

/** Detect whether a history cover is likely a vertical 2:3 movie/drama poster rather than a 16:9 thumbnail. */
export function isPortraitHistoryItem(item: HistoryItem): boolean {
  const srcType = (item.source_type || "").toLowerCase();
  if (srcType === "youtube") return false;
  if (extractHistoryCatalogContext(item)) return true;
  const poster = (item.poster_url || "").toLowerCase();
  if (!poster) return false;
  return /doubanio\.com|4kvm|cilixiong|tmdb\.org/i.test(poster);
}
