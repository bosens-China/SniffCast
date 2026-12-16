import {
  detectInputKind,
  isLoopbackGatewayUrl,
  normalizeHeights,
  parseMagnetUri,
  parseYouTubeUrl,
  type CastJobKind,
} from "@sniffcast/shared";
import { fetchYouTubeCookies } from "@/lib/runtime/bridge";
import { gatewayClient } from "../storeHelpers";
import type { AppState, StoreGet, StoreSet } from "../storeTypes";
import { dispatchCast } from "./castDispatch";
import { createMagnetHistoryActions } from "./magnetHistoryActions";

type CastActionKeys =
  | "castSniffedMedia"
  | "inspectYouTubeQualities"
  | "castYouTube"
  | "inspectMagnet"
  | "castMagnet"
  | "castManualInput"
  | "castTest"
  | "resumeHistory"
  | "deleteHistory";

export function createCastActions(
  set: StoreSet,
  get: StoreGet
): Pick<AppState, CastActionKeys> {
  return {
    ...createMagnetHistoryActions(set, get),

    async castSniffedMedia(item) {
      const selectedDevice = get().selectedDevice;
      if (!selectedDevice) {
        get().showToast("请先在顶部扫描并连接电视", "error");
        return;
      }
      const useProxy =
        item.hasAntiLeech ||
        item.format === "hls" ||
        Boolean(item.manifestText);
      const posterUrl = get().tabSnapshot?.videoSummary?.posterUrl || undefined;
      const kind: CastJobKind = useProxy ? "proxy" : "direct";
      const payload = useProxy
        ? {
            url: item.url,
            title: item.title,
            mime_type: item.mimeType,
            headers: item.headers,
            format: item.format,
            manifest_text: item.manifestText,
            poster_url: posterUrl,
          }
        : {
            url: item.url,
            title: item.title,
            mime_type: item.mimeType,
            poster_url: posterUrl,
            source_type: item.isBlobBacked ? "sniff_blob" : "sniff_direct",
          };

      await dispatchCast(set, get, {
        kind,
        targetKey: item.id,
        busyKey: item.id,
        title: item.title,
        stage: "正在解析并推送到电视...",
        payload,
        successMessage: `投屏成功 · ${item.title}`,
        fallbackError: "未知错误",
        loadingToast: null,
      });
    },

    async inspectYouTubeQualities(url, videoId) {
      if (!videoId || videoId in get().youtubeHeightsById) return;
      if (get().inspectingYouTubeId === videoId) return;
      if (!get().gatewayOnline) return;

      set({ inspectingYouTubeId: videoId });
      try {
        const cookiesTxt = isLoopbackGatewayUrl(get().gatewayUrl)
          ? await fetchYouTubeCookies()
          : undefined;
        const res = await gatewayClient.inspectYouTube({
          url,
          sponsorblock: false,
          cookies_txt: cookiesTxt ?? null,
        });
        const heights = normalizeHeights(res.available_heights);
        set((s) => ({
          youtubeHeightsById: { ...s.youtubeHeightsById, [videoId]: heights },
        }));
      } catch {
        set((s) => ({
          youtubeHeightsById: { ...s.youtubeHeightsById, [videoId]: [] },
        }));
      } finally {
        if (get().inspectingYouTubeId === videoId) {
          set({ inspectingYouTubeId: null });
        }
      }
    },

    async castYouTube(url, title, quality, sponsorblock) {
      const selectedDevice = get().selectedDevice;
      if (!selectedDevice) {
        get().showToast("请先在顶部扫描并连接电视", "error");
        return;
      }
      const parsedYt = parseYouTubeUrl(url, title);
      await dispatchCast(set, get, {
        kind: "youtube",
        targetKey: parsedYt?.videoId || url,
        busyKey: "youtube",
        title,
        stage: "正在解析并推送到电视...",
        payload: { url, title, quality, sponsorblock },
        successMessage: `投屏成功 · ${title}`,
        fallbackError: "YouTube 投屏失败",
        loadingToast: null,
      });
    },

    async castManualInput(raw, title, options) {
      const trimmed = raw.trim();
      if (!trimmed) {
        get().showToast("请先粘贴磁力、YouTube 或视频直链", "error");
        return;
      }
      const kind = detectInputKind(trimmed);
      if (kind === "magnet") {
        const parsed = parseMagnetUri(trimmed, "manual");
        await get().castMagnet(
          trimmed,
          title || parsed?.displayName || "磁力视频",
          options.subtitleMode
        );
        return;
      }
      if (kind === "youtube") {
        const yt = parseYouTubeUrl(trimmed, title);
        await get().castYouTube(
          yt?.url || trimmed,
          title || yt?.title || "YouTube Video",
          options.ytQuality,
          options.sponsorblock
        );
        return;
      }
      if (kind !== "hls" && kind !== "direct_url") {
        get().showToast("无法识别该链接，请输入 magnet:? 或 http(s)://", "error");
        return;
      }

      if (!get().selectedDevice) {
        get().showToast("请先在顶部扫描并连接电视", "error");
        return;
      }
      const isHls = kind === "hls";
      const displayTitle = title || trimmed;

      await dispatchCast(set, get, {
        kind: isHls ? "proxy" : "direct",
        targetKey: trimmed,
        busyKey: "manual_url",
        title: displayTitle,
        stage: "正在推送视频链接到电视...",
        payload: isHls
          ? { url: trimmed, title: title || undefined, headers: {}, format: "hls" }
          : { url: trimmed, title: title || undefined },
        successMessage: isHls ? "HLS 流已推送到电视" : "视频直链已推送到电视",
        fallbackError: "投屏失败",
        loadingToast: isHls
          ? "正在解析 HLS 并推送到电视..."
          : "正在推送视频直链到电视...",
      });
    },
  };
}
