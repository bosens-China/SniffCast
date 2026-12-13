import type { MediaRequestHeaders } from "@sniffcast/shared";
import { parseContentRangeTotal, shouldCaptureMediaRequest } from "@/lib/sniffer";
import { buildSniffedMedia, createMediaId } from "./hlsInspector";
import { appendTabMedia, markTabHintInspected } from "./tabSniffStore";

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
        markTabHintInspected(details.tabId, details.url);

        const isStream = detectedFormat === "hls" || detectedFormat === "dash";
        const urlFilename = details.url.split("/").pop()?.split("?")[0] || "视频流";
        const item = await buildSniffedMedia({
          id: createMediaId("media"),
          url: details.url,
          title: tabTitle || urlFilename,
          format: detectedFormat,
          sourceKind: isStream ? "blob_resolved" : "direct",
          mimeType: contentType || undefined,
          sizeBytes: effectiveSize,
          hasAntiLeech: Boolean(reqHeaders.referer || reqHeaders.cookie || reqHeaders.origin),
          headers: reqHeaders,
          isBlobBacked: isStream,
          pageUrl,
          tabId: details.tabId,
          detectedAt: Date.now(),
        });
        if (!item) return;

        await appendTabMedia(details.tabId, item, pageUrl);
      })();

      return undefined;
    },
    { urls: ["<all_urls>"] },
    ["responseHeaders"]
  );
}
