import type { MagnetCandidate, StreamHealth, YouTubePageContext } from "./types";

const YT_HOSTS = new Set([
  "youtube.com",
  "www.youtube.com",
  "m.youtube.com",
  "music.youtube.com",
  "youtu.be",
  "youtube-nocookie.com",
  "www.youtube-nocookie.com",
]);

const HEX_INFOHASH_RE = /^[a-fA-F0-9]{40}$/;
const BASE32_INFOHASH_RE = /^[a-zA-Z2-7]{32}$/;
const BRACKETED_MAGNET_SIZE_RE =
  /[[【(（]\s*(\d+(?:\.\d+)?)\s*(TiB|GiB|MiB|TB|GB|MB|T|G|M)\s*[\]】)）]/i;
const EXPLICIT_MAGNET_SIZE_RE =
  /(?:^|[\s\-_.,|/:])(\d+(?:\.\d+)?)\s*(TiB|GiB|MiB|TB|GB|MB)(?=$|[\s\-_.,|/:\]】)）])/i;

export function extractSizeFromMagnetLabel(label: string): string | undefined {
  if (!label) return undefined;
  const match =
    label.match(BRACKETED_MAGNET_SIZE_RE) || label.match(EXPLICIT_MAGNET_SIZE_RE);
  if (!match) return undefined;

  const num = Number(match[1]);
  if (!Number.isFinite(num) || num <= 0 || num >= 100_000) {
    return undefined;
  }

  const rawUnit = match[2].toUpperCase();
  const unit = rawUnit.startsWith("T")
    ? "TB"
    : rawUnit.startsWith("G")
      ? "GB"
      : "MB";
  return `${match[1]} ${unit}`;
}

export function cleanYouTubeTitle(rawTitle: string): string {
  return rawTitle
    .replace(/^\(\d+\)\s*/, "")
    .replace(/\s*-\s*YouTube(?:\s+Music)?\s*$/i, "")
    .replace(/\s+/g, " ")
    .trim();
}

export function parseYouTubeUrl(
  rawUrl: string,
  fallbackTitle = ""
): YouTubePageContext | null {
  try {
    const parsed = new URL(rawUrl.trim());
    const host = parsed.hostname.toLowerCase();
    if (!YT_HOSTS.has(host)) {
      return null;
    }

    const pathname = parsed.pathname.replace(/\/+$/, "") || "/";
    const segments = pathname.split("/").filter(Boolean);
    let videoId = "";

    if (host === "youtu.be") {
      videoId = segments[0] || "";
    } else if (pathname === "/watch") {
      videoId = parsed.searchParams.get("v") || "";
    } else if (
      segments[0] === "shorts" ||
      segments[0] === "live" ||
      segments[0] === "embed" ||
      segments[0] === "v"
    ) {
      videoId = segments[1] || "";
    }

    videoId = videoId.trim();
    if (!videoId || !/^[a-zA-Z0-9_-]{11}$/.test(videoId)) {
      return null;
    }

    const cleanTitle = cleanYouTubeTitle(fallbackTitle);

    return {
      videoId,
      url: `https://www.youtube.com/watch?v=${videoId}`,
      title: cleanTitle || `YouTube (${videoId})`,
      thumbnailUrl: `https://i.ytimg.com/vi/${videoId}/hqdefault.jpg`,
    };
  } catch {
    return null;
  }
}

export function isValidBtihHash(hash: string): boolean {
  return HEX_INFOHASH_RE.test(hash) || BASE32_INFOHASH_RE.test(hash);
}

export function parseMagnetUri(
  magnetUri: string,
  source: "page" | "manual" = "page"
): MagnetCandidate | null {
  const trimmed = magnetUri.trim();
  if (!trimmed.toLowerCase().startsWith("magnet:?")) {
    return null;
  }

  const query = trimmed.slice("magnet:?".length);
  let rawHash = "";
  let displayName = "";
  let sizeText: string | undefined;

  try {
    const params = new URLSearchParams(query);
    const xts = params.getAll("xt");
    for (const xt of xts) {
      const m = xt.match(/^urn:btih:([a-zA-Z0-9]+)$/i);
      if (m && isValidBtihHash(m[1])) {
        rawHash = m[1];
        break;
      }
    }

    const dn = params.get("dn");
    if (dn && dn.trim()) {
      displayName = dn.replace(/\s+/g, " ").trim();
    }

    const xl = params.get("xl");
    if (xl && /^\d+$/.test(xl.trim())) {
      const bytes = Number(xl.trim());
      if (bytes > 0) {
        sizeText = formatBytes(bytes);
      }
    }
  } catch {
    // Fallback regex parsing below
  }

  if (!rawHash) {
    const fallbackMatch = trimmed.match(
      /(?:[?&]|^)xt=urn(?:%3a|:)btih(?:%3a|:)([a-zA-Z0-9]{32,40})(?=&|$)/i
    );
    if (fallbackMatch && isValidBtihHash(fallbackMatch[1])) {
      rawHash = fallbackMatch[1];
    }
  }

  if (!rawHash) {
    return null;
  }

  const infoHash = rawHash.toUpperCase();
  if (!displayName) {
    displayName = `磁力资源 ${infoHash.slice(0, 8)}`;
  }
  if (!sizeText) {
    sizeText = extractSizeFromMagnetLabel(displayName);
  }

  return {
    id: `mag_${infoHash}`,
    magnetUri: trimmed,
    infoHash,
    displayName,
    sizeText,
    source,
  };
}

export function isDefaultMagnetName(name: string, infoHash: string): boolean {
  return name.trim() === `磁力资源 ${infoHash.slice(0, 8)}`;
}

export function dedupeMagnets(magnets: MagnetCandidate[]): MagnetCandidate[] {
  const byHash = new Map<string, MagnetCandidate>();

  for (const item of magnets) {
    const hash = item.infoHash.toUpperCase();
    const normalized: MagnetCandidate = {
      ...item,
      infoHash: hash,
      id: `mag_${hash}`,
    };

    const existing = byHash.get(hash);
    if (!existing) {
      byHash.set(hash, normalized);
      continue;
    }

    // Prefer richer metadata (real displayName over fallback, sizeText, longer magnetUri with trackers)
    const existingIsDefault = isDefaultMagnetName(existing.displayName, hash);
    const incomingIsDefault = isDefaultMagnetName(normalized.displayName, hash);

    byHash.set(hash, {
      ...existing,
      displayName:
        existingIsDefault && !incomingIsDefault
          ? normalized.displayName
          : existing.displayName,
      sizeText: existing.sizeText || normalized.sizeText,
      magnetUri:
        normalized.magnetUri.length > existing.magnetUri.length
          ? normalized.magnetUri
          : existing.magnetUri,
      files: existing.files || normalized.files,
    });
  }

  return Array.from(byHash.values());
}

export function extractMagnetsFromText(text: string): MagnetCandidate[] {
  if (!text || !/magnet:\?/i.test(text)) {
    return [];
  }

  const regex = /magnet:\?[^\s"'<>`()[\]{}]+/gi;
  const matches = text.match(regex) || [];
  const parsedList: MagnetCandidate[] = [];

  for (const raw of matches) {
    const cleaned = raw.replace(/[.,;:!?]+$/, "");
    const parsed = parseMagnetUri(cleaned, "page");
    if (parsed) {
      parsedList.push(parsed);
    }
  }

  return dedupeMagnets(parsedList);
}

export type InputKind = "magnet" | "youtube" | "hls" | "direct_url" | "unknown";

export function detectInputKind(raw: string): InputKind {
  const trimmed = raw.trim();
  if (!trimmed) return "unknown";
  if (trimmed.toLowerCase().startsWith("magnet:?")) return "magnet";
  if (parseYouTubeUrl(trimmed)) return "youtube";
  if (/^https?:\/\//i.test(trimmed)) {
    if (trimmed.toLowerCase().includes(".m3u8")) return "hls";
    return "direct_url";
  }
  return "unknown";
}

export function formatDuration(sec?: number): string {
  if (sec == null || !Number.isFinite(sec) || sec < 0) return "00:00";
  const total = Math.floor(sec);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

export function formatBytes(bytes?: number): string {
  if (bytes == null || !Number.isFinite(bytes) || bytes <= 0) return "";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value >= 100 || unit === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[unit]}`;
}

export function formatStreamHealthLine(health: StreamHealth): string {
  const seconds = health.buffer_sec;
  const pct = health.buffer_pct;
  const parts: string[] = [];
  if (
    seconds != null &&
    Number.isFinite(seconds) &&
    seconds >= 0 &&
    (health.mode === "hls" || health.height || (seconds > 0 && !(pct > 0)))
  ) {
    parts.push(`网关已缓存 ${Math.round(seconds)} 秒`);
  } else if (Number.isFinite(pct) && pct >= 0) {
    parts.push(`网关缓存 ${Math.min(100, Math.round(pct))}%`);
  }

  const speed = health.speed_bps;
  parts.push(
    Number.isFinite(speed) && speed >= 0
      ? `${formatBytes(speed) || "0 B"}/s`
      : "速度未知"
  );
  const ratio = health.speed_ratio;
  if (health.complete) parts.push("已读完");
  else if (health.prefetch_paused) parts.push("预取已暂停");
  else if (ratio != null && Number.isFinite(ratio) && ratio >= 0) {
    parts.push(`${ratio.toFixed(2)}×`);
  }
  return parts.join(" · ");
}

export function getHostname(rawUrl: string): string {
  try {
    return new URL(rawUrl).hostname;
  } catch {
    return rawUrl.slice(0, 32);
  }
}
