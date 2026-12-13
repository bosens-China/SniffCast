import { parseMagnetUri } from "@sniffcast/shared";
import { MOCK_STATUS, MOCK_TAB_SNAPSHOT } from "../mocks";
import { gatewayClient } from "../storeHelpers";
import type { AppState, StoreGet, StoreSet } from "../storeTypes";
import { applyMockCast, dispatchCast } from "./castDispatch";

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
      if (get().mockMode) {
        const m = MOCK_TAB_SNAPSHOT.magnets.find(
          (x) => x.infoHash === infoHash
        );
        if (m?.files) {
          set({
            magnetFilesByHash: {
              ...get().magnetFilesByHash,
              [infoHash]: m.files,
            },
          });
        }
        return;
      }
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
      if (get().mockMode) {
        applyMockCast(
          set,
          get,
          {
            ...(get().status || MOCK_STATUS),
            transport_state: "PLAYING",
            position: 0,
            duration: 7200,
            media: { url: magnetUri, title, source_type: "magnet" },
            magnet_stats: {
              downloadSpeedBytes: 12_500_000,
              peers: 36,
              preloadPercent: 100,
              activeFileIndex: fileIndex ?? 0,
            },
          },
          `磁力秒播已启动：${title}`
        );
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
      if (get().mockMode) {
        applyMockCast(
          set,
          get,
          {
            ...(get().status || MOCK_STATUS),
            transport_state: "PLAYING",
            position: 0,
            duration: 30,
            media: { url: `mock://test/${mode}`, title, source_type: "test" },
            magnet_stats: null,
          },
          "测试视频已推送（模拟模式）"
        );
        return;
      }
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
      if (get().mockMode) {
        set({ settingsOpen: false });
        applyMockCast(
          set,
          get,
          {
            ...(get().status || MOCK_STATUS),
            transport_state: "PLAYING",
            position: item.position,
            duration: item.duration,
            media: {
              url: item.url,
              title: item.title,
              source_type: item.source_type,
            },
            magnet_stats: null,
          },
          `正在续播：${item.title}`
        );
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
      if (get().mockMode) {
        set({ history: get().history.filter((h) => h.id !== id) });
        return;
      }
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
