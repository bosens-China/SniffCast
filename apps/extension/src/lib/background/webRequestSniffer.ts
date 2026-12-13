import type {
  MediaRequestHeaders,
  MediaVariant,
  SniffedMedia,
} from "@sniffcast/shared";
import {
  inferResolutionFromUrl,
  mergeSniffedMedia,
  parseContentRangeTotal,
  shouldCaptureMediaRequest,
} from "@/lib/sniffer";
import {
  MAX_MEDIA_PER_TAB,
  enqueueTabMutation,
  getTabMedia,
  inspectHlsPlaylist,
  saveTabMedia,
} from "./tabSniffStore";

const pendingHeaders = new Map<string, MediaRequestHeaders>();

export function registerWebRequestSniffer(): void {
  chrome.webRequest.onBeforeSendHeaders.addListener(
    (details) => {
      if (details.tabId < 0 || !details.requestHeaders) return undefined;
      const headers: MediaRequestHeaders = {};
      for (const h of details.requestHeaders) {
        const name = h.name.toLowerCase();
        if (name === "referer" && h.value) headers.referer = h.value;
        else if (name === "origin" && h.value) headers.origin = h.value;
        else if (name === "cookie" && h.value) headers.cookie = h.value;
        else if (name === "user-agent" && h.value) headers.userAgent = h.value;
      }
      pendingHeaders.set(details.requestId, headers);
      if (pendingHeaders.size > 500) {
        const firstKey = pendingHeaders.keys().next().value;
        if (firstKey) pendingHeaders.delete(firstKey);
      }
      return undefined;
    },
    { urls: ["<all_urls>"] },
    ["requestHeaders", "extraHeaders"]
  );

  chrome.webRequest.onErrorOccurred.addListener(
    (details) => {
      pendingHeaders.delete(details.requestId);
    },
    { urls: ["<all_urls>"] }
  );

  chrome.webRequest.onCompleted.addListener(
    (details) => {
      pendingHeaders.delete(details.requestId);
    },
    { urls: ["<all_urls>"] }
  );

  chrome.webRequest.onHeadersReceived.addListener(
    (details) => {
      if (details.tabId < 0) return undefined;

      const respHeaders = details.responseHeaders || [];
      let contentType = "";
      let contentLength = 0;
      let contentRange = "";

      for (const h of respHeaders) {
        const name = h.name.toLowerCase();
        if (name === "content-type" && h.value) {
          contentType = h.value.split(";")[0].trim();
        } else if (name === "content-length" && h.value) {
          contentLength = Number(h.value) || 0;
        } else if (name === "content-range" && h.value) {
          contentRange = h.value.trim();
        }
      }

      const reqHeaders = pendingHeaders.get(details.requestId) || {};
      pendingHeaders.delete(details.requestId);

      const gate = shouldCaptureMediaRequest({
        url: details.url,
        contentType,
        contentLength,
        contentRange,
        statusCode: details.statusCode,
      });
      if (!gate.capture || !gate.format) {
        return undefined;
      }

      const detectedFormat = gate.format;
      const effectiveSize =
        gate.effectiveSizeBytes ||
        parseContentRangeTotal(contentRange) ||
        contentLength ||
        undefined;

      void (async () => {
        let tabTitle: string;
        let pageUrl: string;
        try {
          const tab = await chrome.tabs.get(details.tabId);
          tabTitle = tab.title || "";
          pageUrl = tab.url || "";
        } catch {
          return;
        }

        const pageGate = shouldCaptureMediaRequest({
          url: details.url,
          contentType,
          contentLength,
          contentRange,
          statusCode: details.statusCode,
          pageUrl,
        });
        if (!pageGate.capture) {
          return;
        }

        let durationSec: number | undefined;
        let resolution = inferResolutionFromUrl(details.url);
        let variants: MediaVariant[] | undefined;
        let blobHint: string | undefined;
        let fingerprint: string | undefined;
        let manifestText: string | undefined;

        if (detectedFormat === "hls") {
          const hlsInfo = await inspectHlsPlaylist(details.url);
          if (hlsInfo.dropAsAd) {
            return;
          }
          durationSec = hlsInfo.durationSec;
          resolution = hlsInfo.resolution || resolution;
          variants = hlsInfo.variants;
          blobHint = hlsInfo.blobHint;
          fingerprint = hlsInfo.fingerprint;
          manifestText = hlsInfo.manifestText;
        }

        const hasAntiLeech = Boolean(
          reqHeaders.referer || reqHeaders.cookie || reqHeaders.origin
        );
        const urlFilename =
          details.url.split("/").pop()?.split("?")[0] || "视频流";
        const item: SniffedMedia = {
          id: `media_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
          url: details.url,
          title: tabTitle ? `${tabTitle}` : urlFilename,
          format: detectedFormat,
          sourceKind:
            detectedFormat === "hls" || detectedFormat === "dash"
              ? "blob_resolved"
              : "direct",
          mimeType: contentType || undefined,
          sizeBytes: effectiveSize,
          durationSec,
          resolution,
          variants,
          hasAntiLeech,
          headers: reqHeaders,
          isBlobBacked: detectedFormat === "hls" || detectedFormat === "dash",
          blobHint,
          fingerprint,
          manifestText,
          pageUrl,
          tabId: details.tabId,
          detectedAt: Date.now(),
        };

        await enqueueTabMutation(details.tabId, async () => {
          const existing = await getTabMedia(details.tabId);
          const merged = mergeSniffedMedia(existing, item, MAX_MEDIA_PER_TAB);
          await saveTabMedia(details.tabId, merged, pageUrl);
        });
      })();

      return undefined;
    },
    { urls: ["<all_urls>"] },
    ["responseHeaders"]
  );
}
