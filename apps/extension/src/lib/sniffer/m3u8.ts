import type { MediaVariant } from "@sniffcast/shared";

export const MIN_HLS_AD_DURATION_SEC = 30; // Filter <30s ad/bumper m3u8 streams

export interface M3u8Variant extends MediaVariant {
  url: string;
  bandwidth?: number;
  averageBandwidth?: number;
  resolution?: string;
  width?: number;
  height?: number;
  codecs?: string;
  frameRate?: number;
  name?: string;
}

export interface M3u8ManifestInfo {
  kind: "master" | "media" | "invalid";
  isMaster: boolean;
  isLive: boolean;
  durationSec?: number;
  segmentCount: number;
  isLikelyAd: boolean;
  isEncrypted: boolean;
  variants: M3u8Variant[];
  bestVariant?: M3u8Variant;
  resolution?: string;
  fingerprint?: string;
}

/**
 * Parse HLS attribute list respecting quoted values containing commas.
 */
export function parseHlsAttributes(raw: string): Record<string, string> {
  const attrs: Record<string, string> = {};
  let i = 0;
  const len = raw.length;

  while (i < len) {
    while (i < len && (raw[i] === "," || raw[i] === " " || raw[i] === "\t")) {
      i += 1;
    }
    const eqIdx = raw.indexOf("=", i);
    if (eqIdx === -1) break;

    const key = raw.slice(i, eqIdx).trim().toUpperCase();
    i = eqIdx + 1;

    let value: string;
    if (raw[i] === '"') {
      i += 1;
      const start = i;
      while (i < len && raw[i] !== '"') {
        i += 1;
      }
      value = raw.slice(start, i);
      if (raw[i] === '"') i += 1;
    } else {
      const start = i;
      while (i < len && raw[i] !== ",") {
        i += 1;
      }
      value = raw.slice(start, i).trim();
    }

    if (key) {
      attrs[key] = value;
    }
  }

  return attrs;
}

export function resolvePlaylistUrl(uri: string, baseUrl: string): string {
  const trimmed = uri.trim();
  if (!trimmed) return trimmed;
  try {
    return new URL(trimmed, baseUrl).toString();
  } catch {
    return trimmed;
  }
}

export function inferResolutionFromUrl(rawUrl: string): string | undefined {
  const lower = rawUrl.toLowerCase();

  const explicit = lower.match(/(?:^|[^0-9])(\d{3,4})x(\d{3,4})(?:$|[^0-9])/);
  if (explicit) {
    const w = Number(explicit[1]);
    const h = Number(explicit[2]);
    if (w >= 320 && w <= 7680 && h >= 180 && h <= 4320) {
      return `${w}x${h}`;
    }
  }

  if (/(?:^|[._\-/=?&])(2160p|4k|uhd)(?:$|[._\-/=?&])/.test(lower)) {
    return "3840x2160";
  }
  if (/(?:^|[._\-/=?&])(1440p|2k)(?:$|[._\-/=?&])/.test(lower)) {
    return "2560x1440";
  }
  if (/(?:^|[._\-/=?&])(1080p|fhd)(?:$|[._\-/=?&])/.test(lower)) {
    return "1920x1080";
  }
  if (/(?:^|[._\-/=?&])(720p|hd)(?:$|[._\-/=?&])/.test(lower)) {
    return "1280x720";
  }
  if (/(?:^|[._\-/=?&])480p(?:$|[._\-/=?&])/.test(lower)) {
    return "854x480";
  }

  return undefined;
}

function compareVariantsDesc(a: M3u8Variant, b: M3u8Variant): number {
  const heightA = a.height || 0;
  const heightB = b.height || 0;
  if (heightA !== heightB) return heightB - heightA;

  const areaA = (a.width || 0) * heightA;
  const areaB = (b.width || 0) * heightB;
  if (areaA !== areaB) return areaB - areaA;

  const bwA = a.bandwidth || a.averageBandwidth || 0;
  const bwB = b.bandwidth || b.averageBandwidth || 0;
  return bwB - bwA;
}

function dedupeVariantsDesc(variants: M3u8Variant[]): M3u8Variant[] {
  const sorted = [...variants].sort(compareVariantsDesc);
  const seenUrls = new Set<string>();
  const seenHeights = new Set<number>();
  const deduped: M3u8Variant[] = [];

  for (const variant of sorted) {
    if (seenUrls.has(variant.url)) continue;
    if (
      typeof variant.height === "number" &&
      variant.height > 0 &&
      seenHeights.has(variant.height)
    ) {
      continue;
    }
    seenUrls.add(variant.url);
    if (typeof variant.height === "number" && variant.height > 0) {
      seenHeights.add(variant.height);
    }
    deduped.push(variant);
  }

  return deduped;
}

export function toMediaVariants(variants: M3u8Variant[]): MediaVariant[] {
  return variants.map((v) => ({
    url: v.url,
    resolution: v.resolution,
    height: v.height,
    bandwidth: v.bandwidth ?? v.averageBandwidth,
  }));
}

export function parseM3u8Manifest(
  text: string,
  baseUrl: string
): M3u8ManifestInfo {
  const empty: M3u8ManifestInfo = {
    kind: "invalid",
    isMaster: false,
    isLive: false,
    segmentCount: 0,
    isLikelyAd: false,
    isEncrypted: false,
    variants: [],
  };

  if (!text || typeof text !== "string") {
    return empty;
  }

  const lines = text
    .replace(/^\uFEFF/, "")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0);

  if (lines.length === 0) {
    return empty;
  }

  const hasExtM3u = lines.some((l) => l.startsWith("#EXTM3U"));
  const hasStreamInf = lines.some((l) => l.startsWith("#EXT-X-STREAM-INF:"));
  const hasExtInf = lines.some((l) => l.startsWith("#EXTINF:"));

  if (!hasExtM3u && !hasStreamInf && !hasExtInf) {
    return empty;
  }

  if (hasStreamInf) {
    const variants: M3u8Variant[] = [];

    for (let i = 0; i < lines.length; i += 1) {
      const line = lines[i];
      if (!line.startsWith("#EXT-X-STREAM-INF:")) continue;

      const attrs = parseHlsAttributes(line.slice("#EXT-X-STREAM-INF:".length));
      let uriLine = "";
      for (let j = i + 1; j < lines.length; j += 1) {
        if (!lines[j].startsWith("#")) {
          uriLine = lines[j];
          i = j;
          break;
        }
        if (lines[j].startsWith("#EXT-X-STREAM-INF:")) {
          i = j - 1;
          break;
        }
      }
      if (!uriLine) continue;

      const resolvedUrl = resolvePlaylistUrl(uriLine, baseUrl);
      const bandwidth = attrs.BANDWIDTH ? Number(attrs.BANDWIDTH) : undefined;
      const averageBandwidth = attrs["AVERAGE-BANDWIDTH"]
        ? Number(attrs["AVERAGE-BANDWIDTH"])
        : undefined;
      const frameRate = attrs["FRAME-RATE"] ? Number(attrs["FRAME-RATE"]) : undefined;

      let width: number | undefined;
      let height: number | undefined;
      let resolution: string | undefined;
      if (attrs.RESOLUTION) {
        const resMatch = attrs.RESOLUTION.match(/^(\d+)x(\d+)$/i);
        if (resMatch) {
          width = Number(resMatch[1]);
          height = Number(resMatch[2]);
          resolution = `${width}x${height}`;
        }
      }
      if (!resolution) {
        resolution = inferResolutionFromUrl(resolvedUrl);
        if (resolution) {
          const [w, h] = resolution.split("x").map(Number);
          width = w;
          height = h;
        }
      }

      variants.push({
        url: resolvedUrl,
        bandwidth: Number.isFinite(bandwidth) ? bandwidth : undefined,
        averageBandwidth: Number.isFinite(averageBandwidth)
          ? averageBandwidth
          : undefined,
        resolution,
        width,
        height,
        codecs: attrs.CODECS || undefined,
        frameRate: Number.isFinite(frameRate) ? frameRate : undefined,
        name: attrs.NAME || undefined,
      });
    }

    const dedupedVariants = dedupeVariantsDesc(variants);
    const bestVariant = dedupedVariants[0];
    const masterFingerprint =
      dedupedVariants.length > 0
        ? `master:${dedupedVariants.map((v) => `${v.resolution || ""}@${v.bandwidth || ""}`).join(",")}`
        : undefined;

    return {
      kind: "master",
      isMaster: true,
      isLive: false,
      segmentCount: 0,
      isLikelyAd: false,
      isEncrypted: false,
      variants: dedupedVariants,
      bestVariant,
      resolution: bestVariant?.resolution || inferResolutionFromUrl(baseUrl),
      fingerprint: masterFingerprint,
    };
  }

  if (hasExtInf) {
    let totalDuration = 0;
    let segmentCount = 0;
    let hasEndList = false;
    let playlistType = "";
    let isEncrypted = false;
    let firstSegPath = "";

    for (const line of lines) {
      if (line.startsWith("#EXTINF:")) {
        const durStr = line.slice("#EXTINF:".length).split(",")[0]?.trim() || "";
        const dur = Number.parseFloat(durStr);
        if (Number.isFinite(dur) && dur >= 0) {
          totalDuration += dur;
          segmentCount += 1;
        }
      } else if (line.startsWith("#EXT-X-ENDLIST")) {
        hasEndList = true;
      } else if (line.startsWith("#EXT-X-PLAYLIST-TYPE:")) {
        playlistType = line
          .slice("#EXT-X-PLAYLIST-TYPE:".length)
          .trim()
          .toUpperCase();
      } else if (line.startsWith("#EXT-X-KEY:")) {
        const keyAttrs = parseHlsAttributes(line.slice("#EXT-X-KEY:".length));
        if (keyAttrs.METHOD && keyAttrs.METHOD.toUpperCase() !== "NONE") {
          isEncrypted = true;
        }
      } else if (!line.startsWith("#") && !firstSegPath) {
        const resolvedSeg = resolvePlaylistUrl(line, baseUrl);
        try {
          firstSegPath = new URL(resolvedSeg).pathname;
        } catch {
          firstSegPath = line.split("?")[0] || line;
        }
      }
    }

    const durationSec = Math.round(totalDuration * 100) / 100;
    const isLive = !hasEndList && playlistType !== "VOD";
    const isLikelyAd =
      !isLive && segmentCount > 0 && durationSec > 0 && durationSec < MIN_HLS_AD_DURATION_SEC;
    const mediaFingerprint = firstSegPath
      ? `media:${firstSegPath}|${segmentCount}|${Math.round(durationSec)}`
      : undefined;

    return {
      kind: "media",
      isMaster: false,
      isLive,
      durationSec,
      segmentCount,
      isLikelyAd,
      isEncrypted,
      variants: [],
      resolution: inferResolutionFromUrl(baseUrl),
      fingerprint: mediaFingerprint,
    };
  }

  return empty;
}

export function formatM3u8Hint(manifest: M3u8ManifestInfo): string | undefined {
  if (manifest.kind === "master" && manifest.variants.length > 0) {
    const topRes = manifest.bestVariant?.resolution;
    const count = manifest.variants.length;
    if (topRes && count > 1) {
      return `HLS 主列表 · ${count} 档画质 (最高 ${topRes})`;
    }
    if (topRes) {
      return `HLS 主列表 · ${topRes}`;
    }
    return `HLS 主列表 · ${count} 路清晰度`;
  }
  if (manifest.kind === "media") {
    if (manifest.isEncrypted) {
      return "HLS 加密流 (AES-128) · 需本地代理转发";
    }
    if (manifest.isLive) {
      return "HLS 实时直播流";
    }
  }
  return undefined;
}
