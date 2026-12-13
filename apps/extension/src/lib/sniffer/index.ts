import type { MediaFormat, SniffedMedia } from "@sniffcast/shared";
import { MIN_HLS_AD_DURATION_SEC } from "./m3u8.ts";

export {
  MIN_HLS_AD_DURATION_SEC,
  formatM3u8Hint,
  inferResolutionFromUrl,
  parseHlsAttributes,
  parseM3u8Manifest,
  resolvePlaylistUrl,
  toMediaVariants,
  type M3u8ManifestInfo,
  type M3u8Variant,
} from "./m3u8.ts";

export const MIN_DIRECT_VIDEO_BYTES = 1024 * 1024; // 1MB filter for tiny decorative clips

const EXCLUDED_PATH_EXT_RE =
  /\.(ts|m4s|m4f|cmfv|cmfa|key|vtt|srt|ass|ssa|jpg|jpeg|png|webp|gif|svg|ico|bmp|avif|css|js|mjs|cjs|map|json|woff|woff2|ttf|otf|eot|html|htm|txt|pdf|zip)$/i;

const NON_MEDIA_MIME_PREFIXES = ["text/", "image/", "font/"];

const NON_MEDIA_MIME_EXACT = new Set([
  "application/json",
  "application/javascript",
  "application/x-javascript",
  "application/ecmascript",
  "application/xhtml+xml",
  "video/mp2t",
  "video/mp2p",
]);

const AD_MEDIA_HOST_RE =
  /(^|\.)(doubleclick\.net|googlesyndication\.com|googleadservices\.com|imasdk\.googleapis\.com|adservice\.google\.com|adsrvr\.org)$/i;

const YOUTUBE_HOST_RE =
  /(^|\.)(youtube\.com|youtu\.be|youtube-nocookie\.com)$/i;

export interface MediaRequestFilterInput {
  url: string;
  contentType?: string;
  contentLength?: number;
  contentRange?: string;
  statusCode?: number;
  pageUrl?: string;
}

export interface MediaRequestFilterResult {
  capture: boolean;
  format: MediaFormat | null;
  effectiveSizeBytes?: number;
  reason?: string;
}

export interface DiscoveredMediaHint {
  url: string;
  format: MediaFormat;
  source: "video_tag" | "source_tag" | "performance_resource";
  mimeType?: string;
  noReferrer?: boolean;
}

function normalizeMimeType(contentType: string): string {
  return contentType.split(";")[0]?.trim().toLowerCase() || "";
}

function parseUrlSafe(rawUrl: string): URL | null {
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

export function isLocalGatewayUrl(rawUrl: string): boolean {
  const parsed = parseUrlSafe(rawUrl);
  if (!parsed) return false;
  const host = parsed.hostname.toLowerCase();
  return host === "127.0.0.1" || host === "localhost" || host === "::1" || host === "[::1]";
}

export function isAdMediaUrl(rawUrl: string): boolean {
  const parsed = parseUrlSafe(rawUrl);
  if (!parsed) return false;
  return AD_MEDIA_HOST_RE.test(parsed.hostname);
}

export function isYouTubePageUrl(rawUrl: string): boolean {
  const parsed = parseUrlSafe(rawUrl);
  if (!parsed) return false;
  return YOUTUBE_HOST_RE.test(parsed.hostname);
}

export function parseContentRangeTotal(contentRange?: string): number {
  if (!contentRange) return 0;
  const match = contentRange.match(/\/\s*(\d+)\s*$/);
  if (!match) return 0;
  const total = Number(match[1]);
  return Number.isFinite(total) && total > 0 ? total : 0;
}

export function detectMediaFormat(
  url: string,
  contentType = ""
): MediaFormat | null {
  const parsed = parseUrlSafe(url);
  if (!parsed) return null;

  const pathname = parsed.pathname.toLowerCase();
  const mime = normalizeMimeType(contentType);

  if (EXCLUDED_PATH_EXT_RE.test(pathname)) return null;

  if (mime) {
    if (NON_MEDIA_MIME_EXACT.has(mime)) return null;
    for (const prefix of NON_MEDIA_MIME_PREFIXES) {
      if (mime.startsWith(prefix)) return null;
    }
  }

  if (
    pathname.endsWith(".m3u8") ||
    pathname.endsWith(".m3u") ||
    pathname.includes(".m3u8/") ||
    mime === "application/vnd.apple.mpegurl" ||
    mime === "application/x-mpegurl" ||
    mime === "audio/mpegurl" ||
    mime === "audio/x-mpegurl" ||
    mime === "vnd.apple.mpegurl"
  ) {
    return "hls";
  }

  if (pathname.endsWith(".mpd") || mime === "application/dash+xml") {
    return "dash";
  }

  if (
    pathname.endsWith(".mkv") ||
    mime === "video/x-matroska" ||
    mime === "video/matroska"
  ) {
    return "mkv";
  }

  if (
    pathname.endsWith(".flv") ||
    mime === "video/x-flv" ||
    mime === "video/flv"
  ) {
    return "flv";
  }

  if (
    pathname.endsWith(".mp4") ||
    pathname.endsWith(".m4v") ||
    mime === "video/mp4"
  ) {
    return "mp4";
  }

  if (
    mime.startsWith("video/") ||
    pathname.endsWith(".webm") ||
    pathname.endsWith(".mov")
  ) {
    return "other";
  }

  return null;
}

export function shouldCaptureMediaRequest(
  input: MediaRequestFilterInput
): MediaRequestFilterResult {
  if (
    typeof input.statusCode === "number" &&
    (input.statusCode < 200 || input.statusCode >= 400)
  ) {
    return { capture: false, format: null, reason: "http_status" };
  }
  if (isLocalGatewayUrl(input.url)) {
    return { capture: false, format: null, reason: "local_gateway" };
  }
  if (isAdMediaUrl(input.url)) {
    return { capture: false, format: null, reason: "ad_host" };
  }

  const lowerUrl = input.url.toLowerCase();
  if (
    lowerUrl.includes("googlevideo.com") &&
    (lowerUrl.includes("videoplayback") ||
      (input.pageUrl && isYouTubePageUrl(input.pageUrl)))
  ) {
    return { capture: false, format: null, reason: "youtube_chunk" };
  }

  const format = detectMediaFormat(input.url, input.contentType || "");
  if (!format) {
    return { capture: false, format: null, reason: "unsupported_format" };
  }

  const rangeTotal = parseContentRangeTotal(input.contentRange);
  const rawLength =
    typeof input.contentLength === "number" && Number.isFinite(input.contentLength)
      ? input.contentLength
      : 0;
  const effectiveSizeBytes =
    rangeTotal > 0 ? rangeTotal : rawLength > 0 ? rawLength : undefined;

  if (
    format !== "hls" &&
    format !== "dash" &&
    effectiveSizeBytes !== undefined &&
    effectiveSizeBytes < MIN_DIRECT_VIDEO_BYTES
  ) {
    return {
      capture: false,
      format,
      effectiveSizeBytes,
      reason: "below_min_size",
    };
  }

  return { capture: true, format, effectiveSizeBytes };
}

export function extractResourceHintUrls(
  urls: string[],
  pageUrl?: string,
  options?: { noReferrer?: boolean }
): DiscoveredMediaHint[] {
  const seen = new Set<string>();
  const hints: DiscoveredMediaHint[] = [];

  for (const raw of urls) {
    if (!raw || seen.has(raw)) continue;
    const gate = shouldCaptureMediaRequest({ url: raw, pageUrl });
    if (!gate.capture || !gate.format) continue;

    seen.add(raw);
    hints.push({
      url: raw,
      format: gate.format,
      source: "performance_resource",
      ...(options?.noReferrer ? { noReferrer: true } : {}),
    });
  }

  return hints;
}

function isSameStreamCandidate(a: SniffedMedia, b: SniffedMedia): boolean {
  if (a.url === b.url) return true;
  if (
    a.variants?.some((v) => v.url === b.url) ||
    b.variants?.some((v) => v.url === a.url)
  ) {
    return true;
  }
  if (a.fingerprint && b.fingerprint && a.fingerprint === b.fingerprint) {
    return true;
  }
  if (
    a.format === "hls" &&
    b.format === "hls" &&
    a.durationSec != null &&
    b.durationSec != null &&
    a.durationSec >= MIN_HLS_AD_DURATION_SEC &&
    Math.abs(a.durationSec - b.durationSec) <= 2
  ) {
    const hostA = parseUrlSafe(a.url)?.hostname.toLowerCase();
    const hostB = parseUrlSafe(b.url)?.hostname.toLowerCase();
    if (hostA && hostA === hostB) return true;
  }
  return false;
}

export function mergeSniffedMedia(
  existing: SniffedMedia[],
  incoming: SniffedMedia,
  maxItems = 30
): SniffedMedia[] {
  const idx = existing.findIndex((item) => isSameStreamCandidate(item, incoming));
  if (idx === -1) {
    return [incoming, ...existing].slice(0, maxItems);
  }

  const current = existing[idx];
  const currentIsMaster = (current.variants?.length || 0) > 1;
  const incomingIsMaster = (incoming.variants?.length || 0) > 1;
  const next = existing.filter((_, i) => i !== idx);

  const sharedMerged = {
    sizeBytes:
      Math.max(current.sizeBytes || 0, incoming.sizeBytes || 0) || undefined,
    hasAntiLeech: current.hasAntiLeech || incoming.hasAntiLeech,
    isBlobBacked: current.isBlobBacked || incoming.isBlobBacked,
    sourceKind:
      current.sourceKind === "blob_resolved" ||
      incoming.sourceKind === "blob_resolved"
        ? ("blob_resolved" as const)
        : current.sourceKind,
    detectedAt: Math.max(current.detectedAt, incoming.detectedAt),
  };

  if (currentIsMaster && !incomingIsMaster) {
    return [
      {
        ...current,
        ...sharedMerged,
        title: current.title || incoming.title,
        mimeType: current.mimeType || incoming.mimeType,
        durationSec: current.durationSec ?? incoming.durationSec,
        headers: { ...incoming.headers, ...current.headers },
      },
      ...next,
    ].slice(0, maxItems);
  }

  if (!currentIsMaster && incomingIsMaster) {
    return [
      {
        ...incoming,
        ...sharedMerged,
        title: incoming.title || current.title,
        mimeType: incoming.mimeType || current.mimeType,
        durationSec: incoming.durationSec ?? current.durationSec,
        headers: { ...current.headers, ...incoming.headers },
      },
      ...next,
    ].slice(0, maxItems);
  }

  const incomingIsNewer = incoming.detectedAt >= current.detectedAt;
  return [
    {
      ...current,
      ...sharedMerged,
      url: incomingIsNewer ? incoming.url : current.url,
      title: current.title || incoming.title,
      mimeType: incoming.mimeType || current.mimeType,
      durationSec: incoming.durationSec ?? current.durationSec,
      resolution: incoming.resolution || current.resolution,
      variants:
        incoming.variants && incoming.variants.length > 0
          ? incoming.variants
          : current.variants,
      headers: incomingIsNewer
        ? { ...current.headers, ...incoming.headers }
        : { ...incoming.headers, ...current.headers },
      blobHint: incoming.blobHint || current.blobHint,
      fingerprint: incoming.fingerprint || current.fingerprint,
      manifestText: incomingIsNewer
        ? incoming.manifestText || current.manifestText
        : current.manifestText || incoming.manifestText,
    },
    ...next,
  ].slice(0, maxItems);
}
