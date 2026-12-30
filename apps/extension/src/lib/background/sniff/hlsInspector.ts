import type { MediaVariant, SniffedMedia } from "@sniffcast/shared";
import {
  formatM3u8Hint,
  inferResolutionFromUrl,
  parseM3u8Manifest,
  toMediaVariants,
  type M3u8ManifestInfo,
} from "@/lib/sniffer";

const M3U8_FETCH_TIMEOUT_MS = 15_000;
const M3U8_VARIANT_FETCH_TIMEOUT_MS = 8_000;
const MAX_CACHED_MANIFEST_CHARS = 1_048_576;

async function fetchTextWithTimeout(
  url: string,
  timeoutMs = M3U8_FETCH_TIMEOUT_MS
): Promise<string | null> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const resp = await fetch(url, {
      credentials: "include",
      signal: controller.signal,
    });
    if (!resp.ok) return null;
    return await resp.text();
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

export async function inspectHlsPlaylist(
  url: string,
  timeoutMs?: number
): Promise<{
  dropAsAd: boolean;
  durationSec?: number;
  resolution?: string;
  variants?: MediaVariant[];
  blobHint?: string;
  fingerprint?: string;
  manifestText?: string;
  manifest?: M3u8ManifestInfo;
}> {
  const deadline = typeof timeoutMs === "number" ? Date.now() + timeoutMs : null;
  const text = await fetchTextWithTimeout(url, timeoutMs ?? M3U8_FETCH_TIMEOUT_MS);
  if (!text) {
    return {
      dropAsAd: false,
      resolution: inferResolutionFromUrl(url),
    };
  }

  const manifest = parseM3u8Manifest(text, url);
  if (manifest.kind === "invalid") {
    return {
      dropAsAd: false,
      resolution: inferResolutionFromUrl(url),
    };
  }

  const cachedManifestText =
    text.length <= MAX_CACHED_MANIFEST_CHARS ? text : undefined;

  if (manifest.kind === "media") {
    if (manifest.isLikelyAd) {
      return { dropAsAd: true, manifest };
    }
    return {
      dropAsAd: false,
      durationSec:
        manifest.durationSec !== undefined
          ? Math.round(manifest.durationSec)
          : undefined,
      resolution: manifest.resolution,
      blobHint: formatM3u8Hint(manifest),
      fingerprint: manifest.fingerprint,
      manifestText: cachedManifestText,
      manifest,
    };
  }

  let durationSec: number | undefined;
  const bestVariantUrl = manifest.bestVariant?.url;
  if (bestVariantUrl && bestVariantUrl !== url) {
    const remainingBudget =
      deadline !== null
        ? Math.min(M3U8_VARIANT_FETCH_TIMEOUT_MS, deadline - Date.now())
        : M3U8_VARIANT_FETCH_TIMEOUT_MS;
    const variantText =
      remainingBudget > 300
        ? await fetchTextWithTimeout(bestVariantUrl, remainingBudget)
        : null;
    if (variantText) {
      const variantManifest = parseM3u8Manifest(variantText, bestVariantUrl);
      if (variantManifest.kind === "media") {
        if (variantManifest.isLikelyAd) {
          return { dropAsAd: true, manifest: variantManifest };
        }
        if (variantManifest.durationSec !== undefined) {
          durationSec = Math.round(variantManifest.durationSec);
        }
      }
    }
  }

  const variants =
    manifest.variants.length > 0 ? toMediaVariants(manifest.variants) : undefined;

  return {
    dropAsAd: false,
    durationSec,
    resolution: manifest.resolution,
    variants,
    blobHint: formatM3u8Hint(manifest),
    fingerprint: manifest.fingerprint,
    manifestText: cachedManifestText,
    manifest,
  };
}

export function createMediaId(prefix: string): string {
  return `${prefix}_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
}

export type SniffedMediaSeed = Omit<
  SniffedMedia,
  "durationSec" | "resolution" | "variants" | "blobHint" | "fingerprint" | "manifestText"
> & {
  fallbackDurationSec?: number;
  fallbackResolution?: string;
  fallbackBlobHint?: string;
  hlsTimeoutMs?: number;
};

/**
 * Shared builder for webRequest captures and page `performance` hints:
 * infers resolution from the URL, inspects HLS playlists (caching the manifest)
 * and returns `null` when the playlist is a <30s ad that must be dropped.
 */
export async function buildSniffedMedia(seed: SniffedMediaSeed): Promise<SniffedMedia | null> {
  const {
    fallbackDurationSec,
    fallbackResolution,
    fallbackBlobHint,
    hlsTimeoutMs,
    ...base
  } = seed;
  const media: SniffedMedia = {
    ...base,
    durationSec: fallbackDurationSec,
    resolution: inferResolutionFromUrl(base.url) || fallbackResolution,
  };

  if (base.format === "hls") {
    const hlsInfo = await inspectHlsPlaylist(base.url, hlsTimeoutMs);
    if (hlsInfo.dropAsAd) return null;
    media.durationSec = hlsInfo.durationSec ?? media.durationSec;
    media.resolution = hlsInfo.resolution || media.resolution;
    media.variants = hlsInfo.variants;
    media.blobHint = hlsInfo.blobHint;
    media.fingerprint = hlsInfo.fingerprint;
    media.manifestText = hlsInfo.manifestText;
  }

  media.blobHint = media.blobHint || fallbackBlobHint;
  return media;
}
