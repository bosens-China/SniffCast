import {
  parseYouTubeUrl,
  type SniffedMedia,
  type TabSniffSnapshot,
} from "@sniffcast/shared";
import { mergeSniffedMedia } from "@/lib/sniffer";
import { sendMessage, type PageContextData } from "@/lib/runtime/messaging";
import { loadTabMedia, removeTabMedia, saveTabMediaList } from "@/lib/runtime/storage";
import { buildSniffedMedia, createMediaId } from "./hlsInspector";

export const MAX_MEDIA_PER_TAB = 30;
const MAX_HLS_MANIFEST_CACHE_PER_TAB = 2;
const HINT_INSPECT_TIMEOUT_MS = 3_500;

function pruneManifestText(
  items: SniffedMedia[],
  maxKeep = MAX_HLS_MANIFEST_CACHE_PER_TAB
): SniffedMedia[] {
  let kept = 0;
  return items.map((item) => {
    if (!item.manifestText) return item;
    if (item.format === "hls" && kept < maxKeep) {
      kept += 1;
      return item;
    }
    const { manifestText: _dropped, ...rest } = item;
    return rest;
  });
}

const tabQueues = new Map<number, Promise<void>>();
export const tabLastUrl = new Map<number, string>();
const tabInspectedHints = new Map<number, Set<string>>();

export function markTabHintInspected(tabId: number, url: string): void {
  if (!url) return;
  let seen = tabInspectedHints.get(tabId);
  if (!seen) {
    seen = new Set<string>();
    tabInspectedHints.set(tabId, seen);
  }
  seen.add(url);
}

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
  tabInspectedHints.delete(tabId);
  void removeTabMedia(tabId);
}

export const getTabMedia = loadTabMedia;

/** Merge one item into the tab's persisted sniff pool inside the per-tab queue. */
export function appendTabMedia(
  tabId: number,
  item: SniffedMedia,
  pageUrl?: string
): Promise<void> {
  return enqueueTabMutation(tabId, async () => {
    const existing = await getTabMedia(tabId);
    await saveTabMedia(tabId, mergeSniffedMedia(existing, item, MAX_MEDIA_PER_TAB), pageUrl);
  });
}

/** Reset a tab's sniff pool (navigation / manual clear) inside the per-tab queue. */
export function resetTabMedia(tabId: number, pageUrl?: string): Promise<void> {
  return enqueueTabMutation(tabId, () => saveTabMedia(tabId, [], pageUrl));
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
  if (items.length === 0) {
    tabInspectedHints.delete(tabId);
  }
  const trimmed = pruneManifestText(items.slice(0, MAX_MEDIA_PER_TAB));
  try {
    await saveTabMediaList(tabId, trimmed);
  } catch {
    const stripped = pruneManifestText(trimmed, 0);
    try {
      await saveTabMediaList(tabId, stripped);
    } catch {
      // Session storage quota exceeded across tabs; degrade without crashing snapshot
    }
  }
  await updateBadge(tabId, trimmed.length, pageUrl);
}

export async function refreshTabBadge(
  tabId: number,
  pageUrl?: string
): Promise<void> {
  const media = await getTabMedia(tabId);
  await updateBadge(tabId, media.length, pageUrl);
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
  let pageData: PageContextData = {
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
    const resp = await sendMessage("COLLECT_PAGE_CONTEXT", undefined, tabId);
    if (resp) {
      pageData = resp;
    }
  } catch {
    // Restricted pages like chrome:// or extension store won't run content scripts
  }

  const { videoSummary } = pageData;
  const hints = Array.isArray(pageData.discoveredMedia) ? pageData.discoveredMedia : [];
  if (hints.length > 0) {
    const existingUrls = new Set(media.map((m) => m.url));
    const inspectedSet = tabInspectedHints.get(tabId);
    const pendingHints: Array<{ idx: number; hint: (typeof hints)[number] }> = [];

    for (const [idx, hint] of hints.entries()) {
      if (existingUrls.has(hint.url) || inspectedSet?.has(hint.url)) continue;
      markTabHintInspected(tabId, hint.url);
      existingUrls.add(hint.url);
      pendingHints.push({ idx, hint });
    }

    if (pendingHints.length > 0) {
      const results = await Promise.all(
        pendingHints.map(({ idx, hint }) => {
          const isStream = hint.format === "hls" || hint.format === "dash";
          const blobStream = Boolean(videoSummary.hasBlobVideo && isStream);
          const attachReferer = Boolean(pageData.pageUrl && !hint.noReferrer);
          const urlFilename = hint.url.split("/").pop()?.split("?")[0] || "视频流";
          return buildSniffedMedia({
            id: createMediaId("hint"),
            url: hint.url,
            title: pageData.pageTitle || urlFilename,
            format: hint.format,
            sourceKind: blobStream ? "blob_resolved" : "direct",
            mimeType: hint.mimeType,
            fallbackDurationSec: videoSummary.durationSec,
            fallbackResolution: videoSummary.resolution,
            fallbackBlobHint: blobStream
              ? "已通过页面资源记录关联 blob: MSE 真实源流"
              : undefined,
            hasAntiLeech: attachReferer,
            headers: attachReferer ? { referer: pageData.pageUrl } : {},
            isBlobBacked: blobStream,
            pageUrl: pageData.pageUrl,
            tabId,
            // Use chronological index (1..N << Date.now()) so retroactive performance
            // entries never clobber a newer webRequest failover URL (?avoid=...),
            // while later hints in the same snapshot still supersede earlier hints.
            detectedAt: idx + 1,
            hlsTimeoutMs: HINT_INSPECT_TIMEOUT_MS,
          });
        })
      );

      let addedAny = false;
      for (const supplemental of results) {
        if (!supplemental) continue;
        media = mergeSniffedMedia(media, supplemental, MAX_MEDIA_PER_TAB);
        addedAny = true;
      }

      if (addedAny) {
        await enqueueTabMutation(tabId, async () => {
          let combined = await getTabMedia(tabId);
          for (const item of media) {
            combined = mergeSniffedMedia(combined, item, MAX_MEDIA_PER_TAB);
          }
          await saveTabMedia(tabId, combined, pageData.pageUrl);
        });
      }
    }
  }

  const enrichedMedia = media.map((m) => {
    const base = {
      ...m,
      resolution: m.resolution || videoSummary.resolution,
      durationSec: m.durationSec || videoSummary.durationSec,
    };
    if (!videoSummary.hasBlobVideo) return base;
    const isStream = m.format === "hls" || m.format === "dash";
    return {
      ...base,
      isBlobBacked: true,
      sourceKind: isStream ? ("blob_resolved" as const) : m.sourceKind,
      blobHint:
        m.blobHint || (isStream ? "已从页面 blob: MSE 播放器还原真实源流" : undefined),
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
    videoSummary,
  };
}
