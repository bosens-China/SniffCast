import {
  cleanYouTubeTitle,
  parseYouTubeUrl,
  type YouTubePageContext,
} from "@sniffcast/shared";

function parseClockDuration(text: string): number | undefined {
  const parts = text
    .trim()
    .split(":")
    .map((p) => Number(p));
  if (parts.some((n) => !Number.isFinite(n) || n < 0)) return undefined;
  if (parts.length === 2) return parts[0] * 60 + parts[1];
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  return undefined;
}

function escapeRegExp(raw: string): string {
  return raw.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function extractBalancedJsonObject(
  source: string,
  openBraceIndex: number
): string | null {
  if (openBraceIndex < 0 || source[openBraceIndex] !== "{") return null;
  let depth = 0;
  let inString = false;
  let escaped = false;

  for (let i = openBraceIndex; i < source.length; i += 1) {
    const ch = source[i];
    if (inString) {
      if (escaped) {
        escaped = false;
      } else if (ch === "\\") {
        escaped = true;
      } else if (ch === '"') {
        inString = false;
      }
      continue;
    }

    if (ch === '"') {
      inString = true;
    } else if (ch === "{") {
      depth += 1;
    } else if (ch === "}") {
      depth -= 1;
      if (depth === 0) {
        return source.slice(openBraceIndex, i + 1);
      }
    }
  }
  return null;
}

function normalizeYouTubeFormatHeight(fmt: {
  mimeType?: unknown;
  height?: unknown;
  width?: unknown;
  qualityLabel?: unknown;
}): number | null {
  const mime =
    typeof fmt.mimeType === "string" ? fmt.mimeType.toLowerCase() : "";
  if (mime && !mime.startsWith("video/")) {
    return null;
  }

  if (typeof fmt.qualityLabel === "string") {
    const m = fmt.qualityLabel.match(/^(\d{3,4})p/i);
    if (m) {
      const h = Number(m[1]);
      if (Number.isFinite(h) && h >= 144 && h <= 4320) return h;
    }
  }

  const rawHeight =
    typeof fmt.height === "number" ? fmt.height : Number(fmt.height);
  if (!Number.isFinite(rawHeight) || rawHeight < 144 || rawHeight > 4320) {
    return null;
  }

  const rawWidth =
    typeof fmt.width === "number" ? fmt.width : Number(fmt.width);
  if (Number.isFinite(rawWidth) && rawWidth >= 144 && rawHeight > rawWidth) {
    return Math.round(rawWidth);
  }
  return Math.round(rawHeight);
}

function collectHeightsFromStreamingDataObject(
  streamingData: unknown
): number[] {
  if (!streamingData || typeof streamingData !== "object") return [];
  const data = streamingData as {
    adaptiveFormats?: unknown[];
    formats?: unknown[];
  };
  const allFormats: unknown[] = [
    ...(Array.isArray(data.adaptiveFormats) ? data.adaptiveFormats : []),
    ...(Array.isArray(data.formats) ? data.formats : []),
  ];

  const heights = new Set<number>();
  for (const item of allFormats) {
    if (!item || typeof item !== "object") continue;
    const h = normalizeYouTubeFormatHeight(
      item as {
        mimeType?: unknown;
        height?: unknown;
        width?: unknown;
        qualityLabel?: unknown;
      }
    );
    if (h !== null) heights.add(h);
  }
  return Array.from(heights).sort((a, b) => b - a);
}

function extractHeightsFromStreamingDataText(
  streamingDataText: string
): number[] {
  const heights = new Set<number>();
  const arrayKeys = ['"adaptiveFormats"', '"formats"'];

  for (const key of arrayKeys) {
    let searchFrom = 0;
    while (true) {
      const keyIdx = streamingDataText.indexOf(key, searchFrom);
      if (keyIdx === -1) break;
      const bracketIdx = streamingDataText.indexOf("[", keyIdx + key.length);
      if (bracketIdx === -1) break;

      let idx = bracketIdx + 1;
      while (idx < streamingDataText.length) {
        while (
          idx < streamingDataText.length &&
          /[\s,]/.test(streamingDataText[idx])
        ) {
          idx += 1;
        }
        if (streamingDataText[idx] === "]") break;
        if (streamingDataText[idx] !== "{") break;

        const objText = extractBalancedJsonObject(streamingDataText, idx);
        if (!objText) break;
        idx += objText.length;

        if (!/"mimeType"\s*:\s*"video\//i.test(objText)) continue;
        const labelMatch = objText.match(/"qualityLabel"\s*:\s*"(\d{3,4})p/i);
        if (labelMatch) {
          const h = Number(labelMatch[1]);
          if (h >= 144 && h <= 4320) {
            heights.add(h);
            continue;
          }
        }
        const heightMatch = objText.match(/"height"\s*:\s*(\d{3,4})\b/);
        if (heightMatch) {
          const h = Number(heightMatch[1]);
          if (h >= 144 && h <= 4320) heights.add(h);
        }
      }

      searchFrom = idx;
    }
  }

  return Array.from(heights).sort((a, b) => b - a);
}

export function detectYouTubeAvailableHeights(videoId: string): number[] {
  if (!videoId) return [];
  const escapedId = escapeRegExp(videoId);
  const videoIdPattern = new RegExp(`"videoId"\\s*:\\s*"${escapedId}"`);
  const videoDetailsIdPattern = new RegExp(
    `"videoDetails"\\s*:\\s*\\{[\\s\\S]{0,600}?"videoId"\\s*:\\s*"${escapedId}"`
  );

  const scripts = document.querySelectorAll("script");
  for (const script of scripts) {
    const text = script.textContent;
    if (!text || text.length < 200) continue;
    if (!text.includes("ytInitialPlayerResponse")) continue;
    if (!text.includes(videoId) || !videoIdPattern.test(text)) continue;

    const assignMatch =
      /ytInitialPlayerResponse(?:\s*["']\s*\])?\s*=\s*\{/.exec(text);
    if (assignMatch) {
      const braceIdx = assignMatch.index + assignMatch[0].length - 1;
      const jsonStr = extractBalancedJsonObject(text, braceIdx);
      if (jsonStr) {
        try {
          const parsed = JSON.parse(jsonStr) as {
            videoDetails?: { videoId?: string };
            streamingData?: unknown;
          };
          if (parsed?.videoDetails?.videoId !== videoId) continue;
          const heights = collectHeightsFromStreamingDataObject(
            parsed.streamingData
          );
          if (heights.length > 0) return heights;
        } catch {
          // Fall through to targeted streamingData extraction
        }
      }
    }

    if (!videoDetailsIdPattern.test(text)) continue;
    const sdMatch = /"streamingData"\s*:\s*\{/.exec(text);
    if (!sdMatch) continue;
    const sdBraceIdx = sdMatch.index + sdMatch[0].length - 1;
    const sdText = extractBalancedJsonObject(text, sdBraceIdx);
    if (!sdText) continue;

    try {
      const heights = collectHeightsFromStreamingDataObject(JSON.parse(sdText));
      if (heights.length > 0) return heights;
    } catch {
      const heights = extractHeightsFromStreamingDataText(sdText);
      if (heights.length > 0) return heights;
    }
  }

  return [];
}

export function collectYouTubeContext(
  fallbackDurationSec?: number
): YouTubePageContext | null {
  const yt = parseYouTubeUrl(window.location.href, document.title);
  if (!yt) return null;

  const isShorts = window.location.pathname.startsWith("/shorts/");
  const titleSelectors = isShorts
    ? [
        "ytd-reel-video-renderer[is-active] h2.title yt-formatted-string",
        "ytd-reel-video-renderer[is-active] h2.title",
      ]
    : [
        "ytd-watch-metadata h1 yt-formatted-string",
        "#above-the-fold #title h1 yt-formatted-string",
        "#title h1 yt-formatted-string",
        "h1.ytd-watch-metadata",
      ];

  for (const sel of titleSelectors) {
    const el = document.querySelector<HTMLElement>(sel);
    const txt = el?.textContent ? cleanYouTubeTitle(el.textContent) : "";
    if (txt) {
      yt.title = txt;
      break;
    }
  }

  const channelSelectors = isShorts
    ? [
        "ytd-reel-video-renderer[is-active] ytd-channel-name a",
        "ytd-reel-video-renderer[is-active] #channel-name a",
      ]
    : [
        "ytd-watch-metadata ytd-channel-name #text a",
        "ytd-watch-metadata ytd-channel-name a",
        "#owner ytd-channel-name a",
        "#owner-name a",
        "#upload-info ytd-channel-name yt-formatted-string",
      ];

  for (const sel of channelSelectors) {
    const el = document.querySelector<HTMLElement>(sel);
    const txt = el?.textContent?.trim();
    if (txt) {
      yt.channel = txt;
      break;
    }
  }

  const mainVideo = document.querySelector<HTMLVideoElement>(
    "video.html5-main-video"
  );
  if (mainVideo && Number.isFinite(mainVideo.duration) && mainVideo.duration > 0) {
    yt.durationSec = Math.floor(mainVideo.duration);
  } else if (fallbackDurationSec && fallbackDurationSec > 0) {
    yt.durationSec = fallbackDurationSec;
  } else {
    const durEl = document.querySelector<HTMLElement>(".ytp-time-duration");
    if (durEl?.textContent) {
      const parsedDur = parseClockDuration(durEl.textContent);
      if (parsedDur && parsedDur > 0) yt.durationSec = parsedDur;
    }
  }

  yt.availableHeights = detectYouTubeAvailableHeights(yt.videoId);
  return yt;
}
