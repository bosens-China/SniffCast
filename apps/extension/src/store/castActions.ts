import {
  MOCK_STATUS,
  MOCK_TAB_SNAPSHOT,
  detectInputKind,
  isLoopbackGatewayUrl,
  parseMagnetUri,
  parseYouTubeUrl,
  type CastJobKind,
} from "@sniffcast/shared";
import { fetchYouTubeCookies } from "@/lib/bridge";
import { applyMockCast, dispatchExtensionCast } from "./castDispatch";
import { createMagnetHistoryActions } from "./magnetHistoryActions";
import {
  gatewayClient,
  hasExtensionRuntime,
  notifyCastStarted,
} from "./storeHelpers";
import type { AppState, StoreGet, StoreSet } from "./storeTypes";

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
      if (get().mockMode) {
        applyMockCast(
          set,
          get,
          {
            ...(get().status || MOCK_STATUS),
            transport_state: "PLAYING",
            position: 0,
            duration: item.durationSec || 1800,
            media: {
              url: item.url,
              upstream_url: item.url,
              title: item.title,
              source_type: item.hasAntiLeech ? "proxy" : "direct",
              mime_type: item.mimeType,
            },
            magnet_stats: null,
          },
          `已投屏：${item.title}`
        );
        return;
      }

      const useProxy =
        item.hasAntiLeech ||
        item.format === "hls" ||
        Boolean(item.manifestText);
      const kind: CastJobKind = useProxy ? "proxy" : "direct";
      const payload = useProxy
        ? {
            url: item.url,
            title: item.title,
            mime_type: item.mimeType,
            headers: item.headers,
            format: item.format,
            manifest_text: item.manifestText,
          }
        : {
            url: item.url,
            title: item.title,
            mime_type: item.mimeType,
            source_type: item.isBlobBacked ? "sniff_blob" : "sniff_direct",
          };

      if (hasExtensionRuntime()) {
        await dispatchExtensionCast(set, get, {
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
        return;
      }

      set({ busyAction: item.id });
      get().showToast(`正在推送到 ${selectedDevice.name}...`, "loading");
      try {
        const status = useProxy
          ? await gatewayClient.castProxy({
              ...payload,
              headers: item.headers,
              format: item.format,
              device_target: selectedDevice.location,
            })
          : await gatewayClient.castDirect({
              url: item.url,
              title: item.title,
              mime_type: item.mimeType,
              source_type: item.isBlobBacked ? "sniff_blob" : "sniff_direct",
              device_target: selectedDevice.location,
            });
        set({ status });
        get().showToast(`投屏成功 · ${item.title}`, "success");
        await notifyCastStarted(
          status,
          get().onCastSuccess,
          get().tabSnapshot?.tabId,
          selectedDevice.location
        );
      } catch (err) {
        get().showToast(
          `投屏失败：${err instanceof Error ? err.message : "未知错误"}`,
          "error"
        );
      } finally {
        set({ busyAction: null });
      }
    },

    async inspectYouTubeQualities(url, videoId) {
      if (!videoId || videoId in get().youtubeHeightsById) return;
      if (get().inspectingYouTubeId === videoId) return;
      if (get().mockMode) {
        const mockHeights =
          MOCK_TAB_SNAPSHOT.youtube?.availableHeights ?? [2160, 1440, 1080, 720];
        set((s) => ({
          youtubeHeightsById: { ...s.youtubeHeightsById, [videoId]: mockHeights },
        }));
        return;
      }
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
        const heights = Array.isArray(res.available_heights)
          ? Array.from(
              new Set(
                res.available_heights.filter(
                  (h): h is number =>
                    typeof h === "number" && Number.isFinite(h) && h > 0
                )
              )
            ).sort((a, b) => b - a)
          : [];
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
      if (get().mockMode) {
        applyMockCast(
          set,
          get,
          {
            ...(get().status || MOCK_STATUS),
            transport_state: "PLAYING",
            position: 0,
            duration: 314,
            media: {
              url,
              upstream_url: url,
              title: `[YouTube ${quality.toUpperCase()}] ${title}`,
              source_type: "youtube",
            },
            magnet_stats: null,
          },
          `YouTube ${quality.toUpperCase()} 已开始投屏`
        );
        return;
      }

      const parsedYt = parseYouTubeUrl(url, title);
      const targetKey = parsedYt?.videoId || url;

      if (hasExtensionRuntime()) {
        await dispatchExtensionCast(set, get, {
          kind: "youtube",
          targetKey,
          busyKey: "youtube",
          title,
          stage: "正在解析并推送到电视...",
          payload: { url, title, quality, sponsorblock },
          successMessage: `投屏成功 · ${title}`,
          fallbackError: "YouTube 投屏失败",
          loadingToast: null,
        });
        return;
      }

      set({ busyAction: "youtube", toast: null });
      try {
        const cookiesTxt = isLoopbackGatewayUrl(get().gatewayUrl)
          ? await fetchYouTubeCookies()
          : undefined;
        const status = await gatewayClient.castYouTube({
          url,
          title,
          quality,
          sponsorblock,
          cookies_txt: cookiesTxt,
          device_target: selectedDevice.location,
        });
        set({ status });
        get().showToast("投屏成功 · 已推送至电视", "success");
        await notifyCastStarted(
          status,
          get().onCastSuccess,
          get().tabSnapshot?.tabId,
          selectedDevice.location
        );
      } catch (err) {
        get().showToast(
          `投屏失败：${err instanceof Error ? err.message : "YouTube 投屏失败"}`,
          "error"
        );
      } finally {
        set({ busyAction: null });
      }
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

      const selectedDevice = get().selectedDevice;
      if (!selectedDevice) {
        get().showToast("请先在顶部扫描并连接电视", "error");
        return;
      }
      const isHls = kind === "hls";
      const displayTitle = title || trimmed;

      if (get().mockMode) {
        applyMockCast(
          set,
          get,
          {
            ...(get().status || MOCK_STATUS),
            transport_state: "PLAYING",
            position: 0,
            duration: 1200,
            media: {
              url: trimmed,
              upstream_url: trimmed,
              title: displayTitle,
              source_type: isHls ? "proxy" : "direct",
            },
            magnet_stats: null,
          },
          isHls ? "HLS 流已推送到电视" : "直链已推送到电视"
        );
        return;
      }

      if (hasExtensionRuntime()) {
        await dispatchExtensionCast(set, get, {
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
        return;
      }

      set({ busyAction: "manual_url" });
      try {
        const status = isHls
          ? await gatewayClient.castProxy({
              url: trimmed,
              title: title || undefined,
              headers: {},
              format: "hls",
              device_target: selectedDevice.location,
            })
          : await gatewayClient.castDirect({
              url: trimmed,
              title: title || undefined,
              device_target: selectedDevice.location,
            });
        set({ status });
        get().showToast(
          isHls ? "HLS 流已推送到电视" : "视频直链已推送到电视",
          "success"
        );
      } catch (err) {
        get().showToast(err instanceof Error ? err.message : "投屏失败", "error");
      } finally {
        set({ busyAction: null });
      }
    },
  };
}
