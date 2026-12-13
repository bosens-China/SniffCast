import {
  parseYouTubeUrl,
  type MediaVariant,
  type PageVideoSummary,
  type SniffedMedia,
  type TabSniffSnapshot,
} from "@sniffcast/shared";
import {
  formatM3u8Hint,
  inferResolutionFromUrl,
  mergeSniffedMedia,
  parseM3u8Manifest,
  toMediaVariants,
  type DiscoveredMediaHint,
  type M3u8ManifestInfo,
} from "@/lib/sniffer";

export const SESSION_PREFIX = "sniff_tab_";
export const MAX_MEDIA_PER_TAB = 30;
const M3U8_FETCH_TIMEOUT_MS = 5000;

const tabQueues = new Map<number, Promise<void>>();
export const tabLastUrl = new Map<number, string>();

export function didNavigateToDifferentPage(
  prevUrl: string | undefined,
  nextUrl: string
): boolean {
  if (!prevUrl || !nextUrl || prevUrl === nextUrl) {
    return false;
  }
  try {
    const prevParsed = new URL(prevUrl);
    const nextParsed = new URL(nextUrl);
    if (
      prevParsed.origin !== nextParsed.origin ||
      prevParsed.pathname !== nextParsed.pathname
    ) {
      return true;
    }
    const prevYt = parseYouTubeUrl(prevUrl);
    const nextYt = parseYouTubeUrl(nextUrl);
    if (prevYt || nextYt) {
      return prevYt?.videoId !== nextYt?.videoId;
    }
    return false;
  } catch {
    return prevUrl !== nextUrl;
  }
}

export function enqueueTabMutation(
  tabId: number,
  task: () => Promise<void>
): Promise<void> {
  const prev = tabQueues.get(tabId) ?? Promise.resolve();
  const next = prev
    .catch(() => undefined)
    .then(task)
    .finally(() => {
      if (tabQueues.get(tabId) === next) {
        tabQueues.delete(tabId);
      }
    });
  tabQueues.set(tabId, next);
  return next;
}

export function cleanupTabTracking(tabId: number): void {
  tabQueues.delete(tabId);
  tabLastUrl.delete(tabId);
  void chrome.storage.session.remove(`${SESSION_PREFIX}${tabId}`);
}

export async function getTabMedia(tabId: number): Promise<SniffedMedia[]> {
  try {
    const key = `${SESSION_PREFIX}${tabId}`;
    const res = await chrome.storage.session.get(key);
    const list = res[key];
    return Array.isArray(list) ? (list as SniffedMedia[]) : [];
  } catch {
    return [];
  }
}

export async function updateBadge(
  tabId: number,
  count: number,
  pageUrl?: string
): Promise<void> {
  try {
    if (count > 0) {
      await chrome.action.setBadgeText({ tabId, text: String(count) });
      await chrome.action.setBadgeBackgroundColor({ tabId, color: "#10b981" });
      return;
    }

    let resolvedUrl = pageUrl;
    if (resolvedUrl === undefined) {
      try {
        const tab = await chrome.tabs.get(tabId);
        resolvedUrl = tab.url || "";
      } catch {
        resolvedUrl = "";
      }
    }

    if (resolvedUrl && parseYouTubeUrl(resolvedUrl)) {
      await chrome.action.setBadgeText({ tabId, text: "YT" });
      await chrome.action.setBadgeBackgroundColor({ tabId, color: "#ef4444" });
      return;
    }

    await chrome.action.setBadgeText({ tabId, text: "" });
  } catch {
    // tab may already be closed
  }
}

export async function saveTabMedia(
  tabId: number,
  items: SniffedMedia[],
  pageUrl?: string
): Promise<void> {
  const key = `${SESSION_PREFIX}${tabId}`;
  const trimmed = items.slice(0, MAX_MEDIA_PER_TAB);
  await chrome.storage.session.set({ [key]: trimmed });
  await updateBadge(tabId, trimmed.length, pageUrl);
}

export async function refreshTabBadge(
  tabId: number,
  pageUrl?: string
): Promise<void> {
  const media = await getTabMedia(tabId);
  await updateBadge(tabId, media.length, pageUrl);
}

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

export async function inspectHlsPlaylist(url: string): Promise<{
  dropAsAd: boolean;
  durationSec?: number;
  resolution?: string;
  variants?: MediaVariant[];
  blobHint?: string;
  fingerprint?: string;
  manifestText?: string;
  manifest?: M3u8ManifestInfo;
}> {
  const text = await fetchTextWithTimeout(url);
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

  const cachedManifestText = text.length <= 256_000 ? text : undefined;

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
    const variantText = await fetchTextWithTimeout(bestVariantUrl, 3500);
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

export async function collectActiveTabSnapshot(): Promise<TabSniffSnapshot | null> {
  const [tab] = await chrome.tabs.query({
    active: true,
    currentWindow: true,
  });
  if (!tab?.id) {
    return null;
  }

  const tabId = tab.id;
  let media = await getTabMedia(tabId);
  let pageData: {
    pageUrl: string;
    pageTitle: string;
    videoSummary: PageVideoSummary;
    magnets: TabSniffSnapshot["magnets"];
    youtube: TabSniffSnapshot["youtube"];
    discoveredMedia?: DiscoveredMediaHint[];
  } = {
    pageUrl: tab.url || "",
    pageTitle: tab.title || "",
    videoSummary: {
      hasVideoTag: false,
      hasBlobVideo: false,
      videoCount: 0,
    },
    magnets: [],
    youtube: parseYouTubeUrl(tab.url || "", tab.title || ""),
    discoveredMedia: [],
  };

  try {
    const resp = await chrome.tabs.sendMessage(tabId, {
      type: "COLLECT_PAGE_CONTEXT",
    });
    if (resp?.ok && resp.data) {
      pageData = resp.data;
    }
  } catch {
    // Restricted pages like chrome:// or extension store won't run content scripts
  }

  const hints = Array.isArray(pageData.discoveredMedia)
    ? pageData.discoveredMedia
    : [];
  if (hints.length > 0) {
    const existingUrls = new Set(media.map((m) => m.url));
    let addedAny = false;

    for (const hint of hints) {
      if (existingUrls.has(hint.url)) continue;

      let durationSec = pageData.videoSummary.durationSec;
      let resolution =
        inferResolutionFromUrl(hint.url) || pageData.videoSummary.resolution;
      let variants: MediaVariant[] | undefined;
      let blobHint: string | undefined;
      let fingerprint: string | undefined;
      let manifestText: string | undefined;

      if (hint.format === "hls") {
        const hlsInfo = await inspectHlsPlaylist(hint.url);
        if (hlsInfo.dropAsAd) continue;
        durationSec = hlsInfo.durationSec ?? durationSec;
        resolution = hlsInfo.resolution || resolution;
        variants = hlsInfo.variants;
        blobHint = hlsInfo.blobHint;
        fingerprint = hlsInfo.fingerprint;
        manifestText = hlsInfo.manifestText;
      }

      if (
        !blobHint &&
        pageData.videoSummary.hasBlobVideo &&
        (hint.format === "hls" || hint.format === "dash")
      ) {
        blobHint = "已通过页面资源记录关联 blob: MSE 真实源流";
      }

      const isStream = hint.format === "hls" || hint.format === "dash";
      const urlFilename =
        hint.url.split("/").pop()?.split("?")[0] || "视频流";
      const supplemental: SniffedMedia = {
        id: `hint_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
        url: hint.url,
        title: pageData.pageTitle || urlFilename,
        format: hint.format,
        sourceKind:
          pageData.videoSummary.hasBlobVideo && isStream
            ? "blob_resolved"
            : "direct",
        mimeType: hint.mimeType,
        durationSec,
        resolution,
        variants,
        hasAntiLeech: Boolean(pageData.pageUrl),
        headers: pageData.pageUrl ? { referer: pageData.pageUrl } : {},
        isBlobBacked: Boolean(pageData.videoSummary.hasBlobVideo && isStream),
        blobHint,
        fingerprint,
        manifestText,
        pageUrl: pageData.pageUrl,
        tabId,
        detectedAt: Date.now(),
      };

      media = mergeSniffedMedia(media, supplemental, MAX_MEDIA_PER_TAB);
      existingUrls.add(hint.url);
      addedAny = true;
    }

    if (addedAny) {
      await enqueueTabMutation(tabId, async () => {
        const latest = await getTabMedia(tabId);
        let combined = latest;
        for (const item of media) {
          combined = mergeSniffedMedia(combined, item, MAX_MEDIA_PER_TAB);
        }
        await saveTabMedia(tabId, combined, pageData.pageUrl);
      });
    }
  }

  const enrichedMedia = media.map((m) => {
    if (pageData.videoSummary.hasBlobVideo) {
      const isStream = m.format === "hls" || m.format === "dash";
      return {
        ...m,
        isBlobBacked: true,
        sourceKind: isStream ? ("blob_resolved" as const) : m.sourceKind,
        resolution: m.resolution || pageData.videoSummary.resolution,
        durationSec: m.durationSec || pageData.videoSummary.durationSec,
        blobHint:
          m.blobHint ||
          (isStream ? "已从页面 blob: MSE 播放器还原真实源流" : undefined),
      };
    }
    return {
      ...m,
      resolution: m.resolution || pageData.videoSummary.resolution,
      durationSec: m.durationSec || pageData.videoSummary.durationSec,
    };
  });

  await updateBadge(tabId, enrichedMedia.length, pageData.pageUrl);

  return {
    tabId,
    pageUrl: pageData.pageUrl,
    pageTitle: pageData.pageTitle,
    media: enrichedMedia,
    magnets: pageData.magnets,
    youtube: pageData.youtube,
    videoSummary: pageData.videoSummary,
  };
}
