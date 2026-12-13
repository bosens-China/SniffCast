import { parseMagnetUri, parseYouTubeUrl, type CastJobKind } from "@sniffcast/shared";
import { detectMediaFormat } from "@/lib/sniffer";
import { executeCastJob, resolveGatewayUrl } from "./castRunner";
import { activateCastSession } from "./remoteHub";

const MENU_ID = "sniffcast-send";

/** Map a right-clicked link / video URL onto a cast job (magnet → YouTube → HLS/direct). */
function resolveContextCast(
  targetUrl: string,
  tab?: chrome.tabs.Tab
): { kind: CastJobKind; payload: Record<string, unknown> } | null {
  const mag = parseMagnetUri(targetUrl, "page");
  if (mag) {
    return {
      kind: "magnet",
      payload: { magnet_uri: mag.magnetUri, title: mag.displayName, subtitle_mode: "auto" },
    };
  }
  const yt = parseYouTubeUrl(targetUrl, tab?.title || "");
  if (yt) {
    return {
      kind: "youtube",
      payload: { url: yt.url, title: yt.title, quality: "4k", sponsorblock: true },
    };
  }
  if (!/^https?:\/\//i.test(targetUrl)) return null;
  const title = tab?.title || targetUrl;
  if (detectMediaFormat(targetUrl) === "hls") {
    return {
      kind: "proxy",
      payload: {
        url: targetUrl,
        title,
        format: "hls",
        headers: tab?.url ? { referer: tab.url } : {},
      },
    };
  }
  return { kind: "direct", payload: { url: targetUrl, title } };
}

export function registerContextMenu(): void {
  chrome.runtime.onInstalled.addListener(() => {
    chrome.contextMenus.removeAll(() => {
      chrome.contextMenus.create({
        id: MENU_ID,
        title: "⚡ 发送到电视播放 (SniffCast)",
        contexts: ["link", "video"],
      });
    });
  });

  chrome.contextMenus.onClicked.addListener((info, tab) => {
    if (info.menuItemId !== MENU_ID) return;
    const job = resolveContextCast(info.linkUrl || info.srcUrl || "", tab);
    if (!job) return;

    void (async () => {
      const gatewayUrl = await resolveGatewayUrl();
      const status = await executeCastJob(job.kind, job.payload, gatewayUrl, Date.now());
      await activateCastSession(status, typeof tab?.id === "number" ? tab.id : null, true);
    })().catch((err) => console.warn("Context menu cast error:", err));
  });
}
