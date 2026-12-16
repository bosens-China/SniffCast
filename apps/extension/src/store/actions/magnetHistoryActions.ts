import { parseMagnetUri } from "@sniffcast/shared";
import { gatewayClient } from "../storeHelpers";
import type { AppState, StoreGet, StoreSet } from "../storeTypes";
import { dispatchCast } from "./castDispatch";

type MagnetHistoryActionKeys =
  | "inspectMagnet"
  | "castMagnet"
  | "castTest"
  | "resumeHistory"
  | "deleteHistory";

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
      if (!get().selectedDevice) {
        get().showToast("请先在顶部扫描并连接电视", "error");
        return;
      }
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
      if (!get().selectedDevice) {
        get().showToast("请先连接电视", "error");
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
