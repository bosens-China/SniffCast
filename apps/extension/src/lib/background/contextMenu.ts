import {
  isLoopbackGatewayUrl,
  parseMagnetUri,
  parseYouTubeUrl,
} from "@sniffcast/shared";
import { detectMediaFormat } from "@/lib/sniffer";
import {
  exportYouTubeCookiesNetscape,
  getGatewayClient,
} from "@/lib/background/castRunner";
import { activateCastSession } from "@/lib/background/remoteHub";

export function registerContextMenu(): void {
  chrome.runtime.onInstalled.addListener(() => {
    chrome.contextMenus.removeAll(() => {
      chrome.contextMenus.create({
        id: "sniffcast-send",
        title: "⚡ 发送到电视播放 (SniffCast)",
        contexts: ["link", "video"],
      });
    });
  });

  chrome.contextMenus.onClicked.addListener((info, tab) => {
    if (info.menuItemId !== "sniffcast-send") return;
    const targetUrl = info.linkUrl || info.srcUrl || "";
    if (!targetUrl) return;

    void (async () => {
      const client = await getGatewayClient();
      const tabId = typeof tab?.id === "number" ? tab.id : null;
      const mag = parseMagnetUri(targetUrl, "page");
      if (mag) {
        const status = await client.castMagnet({
          magnet_uri: mag.magnetUri,
          title: mag.displayName,
          subtitle_mode: "auto",
        });
        await activateCastSession(status, tabId, true);
        return;
      }
      const yt = parseYouTubeUrl(targetUrl, tab?.title || "");
      if (yt) {
        const cookiesTxt = isLoopbackGatewayUrl(client.getBaseUrl())
          ? await exportYouTubeCookiesNetscape()
          : undefined;
        const status = await client.castYouTube({
          url: yt.url,
          title: yt.title,
          quality: "4k",
          sponsorblock: true,
          cookies_txt: cookiesTxt,
        });
        await activateCastSession(status, tabId, true);
        return;
      }
      if (/^https?:\/\//i.test(targetUrl)) {
        const status =
          detectMediaFormat(targetUrl) === "hls"
            ? await client.castProxy({
                url: targetUrl,
                title: tab?.title || targetUrl,
                format: "hls",
                headers: tab?.url ? { referer: tab.url } : {},
              })
            : await client.castDirect({
                url: targetUrl,
                title: tab?.title || targetUrl,
              });
        await activateCastSession(status, tabId, true);
      }
    })().catch((err) => console.warn("Context menu cast error:", err));
  });
}
