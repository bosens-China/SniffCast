import type { PageVideoSummary } from "@sniffcast/shared";
import {
  detectMediaFormat,
  extractResourceHintUrls,
  shouldCaptureMediaRequest,
  type DiscoveredMediaHint,
} from "@/lib/sniffer";
import { collectMagnetsFromPage } from "./magnetDom";
import { collectYouTubeContext } from "./youtubeDom";

function querySelectorAllDeep<T extends Element>(
  root: Document | ShadowRoot | Element,
  selector: string,
  maxDepth = 4
): T[] {
  const results: T[] = [];
  const visit = (node: Document | ShadowRoot | Element, depth: number) => {
    try {
      results.push(...Array.from(node.querySelectorAll<T>(selector)));
    } catch {
      return;
    }
    if (depth >= maxDepth) return;
    try {
      const all = node.querySelectorAll("*");
      for (const el of all) {
        if (el.shadowRoot) {
          visit(el.shadowRoot, depth + 1);
        }
      }
    } catch {
      // ignore cross-origin or restricted roots
    }
  };
  visit(root, 0);
  return results;
}

function resolveHttpUrl(raw: string): string | null {
  const trimmed = raw.trim();
  if (!trimmed || trimmed.startsWith("blob:") || trimmed.startsWith("data:")) {
    return null;
  }
  try {
    const resolved = new URL(trimmed, window.location.href);
    if (resolved.protocol === "http:" || resolved.protocol === "https:") {
      return resolved.toString();
    }
    return null;
  } catch {
    return null;
  }
}

export function collectPageContext() {
  const videos = querySelectorAllDeep<HTMLVideoElement>(document, "video");
  let hasBlobVideo = false;
  let durationSec: number | undefined;
  let resolution: string | undefined;
  let bestResolutionArea = 0;
  let posterUrl: string | undefined;
  let isDrmSuspected = false;

  const discoveredMap = new Map<string, DiscoveredMediaHint>();
  const addDiscovered = (
    rawUrl: string,
    source: DiscoveredMediaHint["source"],
    mimeType?: string
  ) => {
    const resolved = resolveHttpUrl(rawUrl);
    if (!resolved || discoveredMap.has(resolved)) return;
    const gate = shouldCaptureMediaRequest({
      url: resolved,
      contentType: mimeType || "",
      pageUrl: window.location.href,
    });
    const format = gate.capture
      ? gate.format
      : detectMediaFormat(resolved, mimeType || "");
    if (!format || !gate.capture) return;
    discoveredMap.set(resolved, {
      url: resolved,
      format,
      source,
      mimeType: mimeType || undefined,
    });
  };

  for (const v of videos) {
    const currentSrc = v.currentSrc || "";
    const attrSrc = v.getAttribute("src") || v.src || "";
    if (currentSrc.startsWith("blob:") || attrSrc.startsWith("blob:")) {
      hasBlobVideo = true;
    }

    if (currentSrc && !currentSrc.startsWith("blob:")) {
      addDiscovered(currentSrc, "video_tag");
    }
    if (attrSrc && !attrSrc.startsWith("blob:")) {
      addDiscovered(attrSrc, "video_tag");
    }

    const sources = Array.from(v.querySelectorAll<HTMLSourceElement>("source"));
    for (const s of sources) {
      const sUrl = s.getAttribute("src") || s.src || "";
      if (sUrl.startsWith("blob:")) {
        hasBlobVideo = true;
      } else if (sUrl) {
        addDiscovered(sUrl, "source_tag", s.type || undefined);
      }
    }

    if (v.mediaKeys) isDrmSuspected = true;
    if (Number.isFinite(v.duration) && v.duration > 0) {
      durationSec = Math.max(durationSec || 0, Math.floor(v.duration));
    }
    if (v.videoWidth > 0 && v.videoHeight > 0) {
      const area = v.videoWidth * v.videoHeight;
      if (area > bestResolutionArea) {
        bestResolutionArea = area;
        resolution = `${v.videoWidth}x${v.videoHeight}`;
      }
    }
    if (v.poster && !posterUrl) {
      posterUrl = v.poster;
    }
  }

  try {
    const entries = performance.getEntriesByType("resource");
    const entryUrls = entries
      .map((entry) => entry.name)
      .filter((name): name is string => typeof name === "string" && name.length > 0);
    const resourceHints = extractResourceHintUrls(entryUrls, window.location.href);
    for (const hint of resourceHints) {
      if (!discoveredMap.has(hint.url)) {
        discoveredMap.set(hint.url, hint);
      }
    }
  } catch {
    // Performance API unavailable or restricted
  }

  const videoSummary: PageVideoSummary = {
    hasVideoTag: videos.length > 0,
    hasBlobVideo,
    videoCount: videos.length,
    durationSec,
    resolution,
    posterUrl,
    isDrmSuspected,
  };

  return {
    pageUrl: window.location.href,
    pageTitle: document.title,
    videoSummary,
    magnets: collectMagnetsFromPage(),
    youtube: collectYouTubeContext(durationSec),
    discoveredMedia: Array.from(discoveredMap.values()),
  };
}
