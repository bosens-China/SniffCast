import {
  parseMagnetUri,
  resolveHistoryResumePlan,
  type HistoryItem,
} from "@sniffcast/shared";
import { ensureDeviceForCast } from "../deviceGate";
import { gatewayClient, persistGatewayCacheFromState } from "../storeHelpers";
import type { AppState, StoreGet, StoreSet } from "../storeTypes";
import { dispatchCast } from "./castDispatch";

type MagnetHistoryActionKeys =
  | "inspectMagnet"
  | "castMagnet"
  | "castTest"
  | "resumeHistory"
  | "deleteHistory";

const ONLINE_SNIFF_POLL_MS = 1000;
const ONLINE_SNIFF_MAX_WAIT_MS = 30_000;

async function openFallbackPage(url: string): Promise<boolean> {
  try {
    if (typeof chrome !== "undefined" && chrome.tabs?.create) {
      await chrome.tabs.create({ url });
      return true;
    }
  } catch {
    // ignore outside extension tab context
  }
  return false;
}

async function resumeOnlineHistory(
  set: StoreSet,
  get: StoreGet,
  item: HistoryItem,
  url: string,
  title: string,
  posterUrl?: string
): Promise<void> {
  set({ busyAction: item.id, settingsOpen: false });
  get().showToast(`正在重新嗅探并续播：${title}...`, "loading");
  try {
    let snap = await gatewayClient.createSniffJob({ url });
    const deadline = Date.now() + ONLINE_SNIFF_MAX_WAIT_MS;
    while (
      (snap.status === "queued" || snap.status === "running") &&
      Date.now() < deadline
    ) {
      await new Promise((r) => setTimeout(r, ONLINE_SNIFF_POLL_MS));
      snap = await gatewayClient.getSniffJob(snap.job_id);
    }

    const firstMedia = snap.media[0];
    if (snap.status === "completed" && firstMedia) {
      const status = await gatewayClient.castSniffMedia({
        job_id: snap.job_id,
        media_id: firstMedia.id,
        title,
        poster_url: posterUrl ?? null,
        start_position: item.position > 0 ? item.position : undefined,
        device_target: get().selectedDevice?.location,
      });
      const selectedDevice = status.device ?? get().selectedDevice;
      set({ status, selectedDevice });
      persistGatewayCacheFromState(get(), { selectedDevice, status });
      await get().syncTabCastSessions();
      get().showToast(`已从断点续播：${title}`, "success");
      return;
    }

    if (await openFallbackPage(url)) {
      get().showToast("该页面需在浏览器内重新嗅探，已为你打开原页面", "info");
      return;
    }
    throw new Error(snap.error || "未能重新解析该网页视频流");
  } catch (err) {
    if (await openFallbackPage(url)) {
      get().showToast("重新嗅探失败，已为你打开原页面继续播放", "info");
      return;
    }
    get().showToast(
      `续播失败：${err instanceof Error ? err.message : "未知错误"}`,
      "error"
    );
  } finally {
    set({ busyAction: null });
  }
}

export function createMagnetHistoryActions(
  set: StoreSet,
  get: StoreGet
): Pick<AppState, MagnetHistoryActionKeys> {
  return {
    async inspectMagnet(magnetUri, infoHash) {
      set({ busyAction: `inspect_${infoHash}` });
      try {
        const res = await gatewayClient.inspectMagnet(magnetUri);
        set({
          magnetFilesByHash: {
            ...get().magnetFilesByHash,
            [infoHash]: res.files,
          },
        });
      } catch (err) {
        get().showToast(
          err instanceof Error ? err.message : "解析磁力文件列表失败",
          "error"
        );
      } finally {
        set({ busyAction: null });
      }
    },

    async castMagnet(magnetUri, title, subtitleMode, fileIndex) {
      await ensureDeviceForCast(set, get, title, async () => {
        const parsed = parseMagnetUri(magnetUri, "manual");
        const busyKey = `magnet_${magnetUri.slice(0, 32)}`;
        await dispatchCast(set, get, {
          kind: "magnet",
          targetKey: parsed?.infoHash || busyKey,
          busyKey,
          title,
          stage: "正在连接磁力节点并推送到电视...",
          payload: {
            magnet_uri: magnetUri,
            title,
            file_index: fileIndex,
            subtitle_mode: subtitleMode,
          },
          successMessage: `投屏成功 · ${title}`,
          fallbackError: "磁力投屏失败",
          loadingToast: "正在连接磁力节点并推送到电视...",
        });
      });
    },

    async castTest(mode) {
      if (!get().selectedDevice) {
        get().showToast("请先扫描并连接电视", "error");
        return;
      }
      const title = `SniffCast 本地测试 (${mode})`;
      const targetKey = `test_${mode}`;
      await dispatchCast(set, get, {
        kind: "test",
        targetKey,
        busyKey: targetKey,
        title,
        stage: "正在推送本地测试视频...",
        payload: { mode },
        successMessage: "本地测试视频已推送，请观察电视画面",
        fallbackError: "测试投屏失败",
        loadingToast: "正在推送本地测试视频...",
      });
    },

    async resumeHistory(item) {
      const plan = resolveHistoryResumePlan(item);
      await ensureDeviceForCast(set, get, item.title, async () => {
        const startPos = item.position > 0 ? item.position : undefined;

        if (plan.kind === "youtube") {
          await dispatchCast(set, get, {
            kind: "youtube",
            targetKey: item.id,
            busyKey: item.id,
            title: plan.title,
            stage: `正在续播：${plan.title}...`,
            payload: {
              url: plan.url,
              title: plan.title,
              poster_url: plan.posterUrl ?? null,
              quality: "best",
              sponsorblock: true,
              ...(startPos !== undefined ? { start_position: startPos } : {}),
            },
            successMessage: `已从断点续播：${plan.title}`,
            fallbackError: "续播失败",
            loadingToast: `正在续播：${plan.title}...`,
            closeSettings: true,
          });
          return;
        }

        if (plan.kind === "magnet") {
          await dispatchCast(set, get, {
            kind: "magnet",
            targetKey: item.id,
            busyKey: item.id,
            title: plan.title,
            stage: `正在续播：${plan.title}...`,
            payload: {
              magnet_uri: plan.magnetUri,
              title: plan.title,
              file_index: plan.fileIndex,
              subtitle_mode: plan.subtitleMode,
              poster_url: plan.posterUrl ?? null,
              ...(startPos !== undefined ? { start_position: startPos } : {}),
            },
            successMessage: `已从断点续播：${plan.title}`,
            fallbackError: "续播失败",
            loadingToast: `正在续播：${plan.title}...`,
            closeSettings: true,
          });
          return;
        }

        if (plan.kind === "local") {
          await dispatchCast(set, get, {
            kind: "local",
            targetKey: item.id,
            busyKey: item.id,
            title: item.title,
            stage: `正在续播：${item.title}...`,
            payload: {
              ...plan.source,
              ...(startPos !== undefined ? { start_position: startPos } : {}),
            },
            successMessage: `已从断点续播：${item.title}`,
            fallbackError: "续播失败",
            loadingToast: `正在续播：${item.title}...`,
            closeSettings: true,
          });
          return;
        }

        if (plan.kind === "online") {
          await resumeOnlineHistory(
            set,
            get,
            item,
            plan.url,
            plan.title,
            plan.posterUrl
          );
          return;
        }

        const upstreamUrl =
          typeof item.extra?.upstream_url === "string"
            ? item.extra.upstream_url.trim()
            : "";
        if (
          /\/proxy\//i.test(item.url) &&
          /^https?:\/\//i.test(upstreamUrl)
        ) {
          await dispatchCast(set, get, {
            kind: "proxy",
            targetKey: item.id,
            busyKey: item.id,
            title: item.title,
            stage: `正在续播：${item.title}...`,
            payload: {
              url: upstreamUrl,
              title: item.title,
              headers: {},
              format: /\.m3u8(\?|$)/i.test(upstreamUrl) ? "hls" : "other",
              subtitle_url: item.subtitle_url ?? null,
              poster_url: item.poster_url ?? null,
              ...(startPos !== undefined ? { start_position: startPos } : {}),
            },
            successMessage: `已从断点续播：${item.title}`,
            fallbackError: "续播失败",
            loadingToast: `正在续播：${item.title}...`,
            closeSettings: true,
          });
          return;
        }

        await dispatchCast(set, get, {
          kind: "resume",
          targetKey: item.id,
          busyKey: item.id,
          title: item.title,
          stage: `正在续播：${item.title}...`,
          payload: {
            url: item.url,
            title: item.title,
            subtitle_url: item.subtitle_url,
            poster_url: item.poster_url ?? null,
            source_type: item.source_type,
            start_position: item.position,
          },
          successMessage: `已从断点续播：${item.title}`,
          fallbackError: "续播失败",
          loadingToast: `正在续播：${item.title}...`,
          closeSettings: true,
        });
      });
    },

    async deleteHistory(id) {
      try {
        await gatewayClient.deleteHistory(id);
        set({ history: get().history.filter((h) => h.id !== id) });
      } catch (err) {
        get().showToast(
          err instanceof Error ? err.message : "删除失败",
          "error"
        );
      }
    },
  };
}
