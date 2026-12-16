import {
  dedupeMagnets,
  type MagnetCandidate,
  type PageVideoSummary,
} from "@sniffcast/shared";
import {
  detectMediaFormat,
  extractResourceHintUrls,
  shouldCaptureMediaRequest,
  type DiscoveredMediaHint,
} from "@/lib/sniffer";
import { collectMagnetsFromPage } from "./magnetDom";
import { collectYouTubeContext } from "./youtubeDom";

interface AccessibleFrameContext {
  doc: Document;
  win: Window;
  noReferrer: boolean;
}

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

function hasNoReferrerPolicy(doc: Document): boolean {
  try {
    const metas = Array.from(
      doc.querySelectorAll<HTMLMetaElement>('meta[name="referrer" i]')
    );
    return metas.some((m) => {
      const val = (m.getAttribute("content") || "").trim().toLowerCase();
      return val === "never" || val === "no-referrer" || val === "none";
    });
  } catch {
    return false;
  }
}

function collectAccessibleFrames(
  rootDoc: Document,
  rootWin: Window,
  maxDepth = 3
): AccessibleFrameContext[] {
  const frames: AccessibleFrameContext[] = [];
  const seenDocs = new Set<Document>();

  const visit = (
    doc: Document,
    win: Window,
    depth: number,
    inheritedNoRef: boolean
  ) => {
    if (seenDocs.has(doc)) return;
    seenDocs.add(doc);
    const noReferrer = inheritedNoRef || hasNoReferrerPolicy(doc);
    frames.push({ doc, win, noReferrer });
    if (depth >= maxDepth) return;

    const iframes = querySelectorAllDeep<HTMLIFrameElement>(doc, "iframe", 2);
    for (const frame of iframes) {
      try {
        const childDoc = frame.contentDocument;
        const childWin = frame.contentWindow;
        const frameRefPolicy = (frame.getAttribute("referrerpolicy") || "")
          .trim()
          .toLowerCase();
        const childNoRef =
          noReferrer ||
          frameRefPolicy === "no-referrer" ||
          frameRefPolicy === "never";
        if (childDoc && childWin) {
          visit(childDoc, childWin, depth + 1, childNoRef);
        }
      } catch {
        // Cross-origin iframe; ignore safely
      }
    }
  };

  visit(rootDoc, rootWin, 0, false);
  return frames;
}

function resolveHttpUrl(raw: string, baseHref = window.location.href): string | null {
  const trimmed = raw.trim();
  if (!trimmed || trimmed.startsWith("blob:") || trimmed.startsWith("data:")) {
    return null;
  }
  try {
    const resolved = new URL(trimmed, baseHref);
    if (resolved.protocol === "http:" || resolved.protocol === "https:") {
      return resolved.toString();
    }
    return null;
  } catch {
    return null;
  }
}

export function collectPageContext() {
  const accessibleFrames = collectAccessibleFrames(document, window);
  let totalVideos = 0;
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
    baseHref: string,
    noReferrer: boolean,
    mimeType?: string
  ) => {
    const resolved = resolveHttpUrl(rawUrl, baseHref);
    if (!resolved) return;
    const existing = discoveredMap.get(resolved);
    if (existing) {
      if (noReferrer && !existing.noReferrer) {
        existing.noReferrer = true;
      }
      return;
    }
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
      ...(noReferrer ? { noReferrer: true } : {}),
    });
  };

  const allMagnets: MagnetCandidate[] = [];

  for (const frameCtx of accessibleFrames) {
    let frameBaseUrl = window.location.href;
    try {
      if (frameCtx.win.location?.href && frameCtx.win.location.href !== "about:blank") {
        frameBaseUrl = frameCtx.win.location.href;
      }
    } catch {
      // keep top window location
    }

    const videos = querySelectorAllDeep<HTMLVideoElement>(frameCtx.doc, "video");
    totalVideos += videos.length;

    for (const v of videos) {
      const currentSrc = v.currentSrc || "";
      const attrSrc = v.getAttribute("src") || v.src || "";
      if (currentSrc.startsWith("blob:") || attrSrc.startsWith("blob:")) {
        hasBlobVideo = true;
      }

      if (currentSrc && !currentSrc.startsWith("blob:")) {
        addDiscovered(currentSrc, "video_tag", frameBaseUrl, frameCtx.noReferrer);
      }
      if (attrSrc && !attrSrc.startsWith("blob:")) {
        addDiscovered(attrSrc, "video_tag", frameBaseUrl, frameCtx.noReferrer);
      }

      const sources = Array.from(v.querySelectorAll<HTMLSourceElement>("source"));
      for (const s of sources) {
        const sUrl = s.getAttribute("src") || s.src || "";
        if (sUrl.startsWith("blob:")) {
          hasBlobVideo = true;
        } else if (sUrl) {
          addDiscovered(
            sUrl,
            "source_tag",
            frameBaseUrl,
            frameCtx.noReferrer,
            s.type || undefined
          );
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
      const entries = frameCtx.win.performance.getEntriesByType("resource");
      const entryUrls = entries
        .map((entry) => entry.name)
        .filter((name): name is string => typeof name === "string" && name.length > 0);
      const resourceHints = extractResourceHintUrls(
        entryUrls,
        window.location.href,
        { noReferrer: frameCtx.noReferrer }
      );
      for (const hint of resourceHints) {
        const existing = discoveredMap.get(hint.url);
        if (!existing) {
          discoveredMap.set(hint.url, hint);
        } else if (hint.noReferrer && !existing.noReferrer) {
          existing.noReferrer = true;
        }
      }
    } catch {
      // Performance API unavailable or restricted
    }

    try {
      allMagnets.push(...collectMagnetsFromPage(frameCtx.doc));
    } catch {
      // ignore restricted frame DOM
    }
  }

  if (!posterUrl) {
    const coverSelectors = [
      'meta[property="og:image:secure_url" i]',
      'meta[property="og:image" i]',
      'meta[name="twitter:image" i]',
      'meta[name="twitter:image:src" i]',
      'meta[itemprop="thumbnailUrl" i]',
      'link[rel="image_src" i]',
    ];
    for (const sel of coverSelectors) {
      const el = document.querySelector(sel);
      const raw = (el?.getAttribute("content") || el?.getAttribute("href") || "").trim();
      const resolved = resolveHttpUrl(raw, window.location.href);
      if (resolved) {
        posterUrl = resolved;
        break;
      }
    }
  }

  const videoSummary: PageVideoSummary = {
    hasVideoTag: totalVideos > 0,
    hasBlobVideo,
    videoCount: totalVideos,
    durationSec,
    resolution,
    posterUrl,
    isDrmSuspected,
  };

  return {
    pageUrl: window.location.href,
    pageTitle: document.title,
    videoSummary,
    magnets: dedupeMagnets(allMagnets),
    youtube: collectYouTubeContext(durationSec),
    discoveredMedia: Array.from(discoveredMap.values()),
  };
}
