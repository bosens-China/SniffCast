import {
  MOCK_CAPABILITIES,
  MOCK_DEVICES,
  MOCK_HISTORY,
  MOCK_STATUS,
  MOCK_TAB_SNAPSHOT,
} from "@sniffcast/shared";
import {
  clearTabSniffPool,
  fetchActiveTabSnapshot,
  fetchTabCastSessions,
  saveCachedGatewayState,
} from "@/lib/bridge";
import {
  findCurrentTabSession,
  gatewayClient,
  resolveTargetDeviceForTab,
  sendRuntimeMessageWithTimeout,
} from "./storeHelpers";
import type { AppState, StoreGet, StoreSet } from "./storeTypes";

type SyncActionKeys =
  | "refreshAll"
  | "refreshTabSnapshot"
  | "clearSniffed"
  | "pollStatus"
  | "summonFloatingRemote";

export function createSyncActions(
  set: StoreSet,
  get: StoreGet
): Pick<AppState, SyncActionKeys> {
  return {
    async refreshTabSnapshot() {
      if (get().mockMode) {
        set({ tabSnapshot: MOCK_TAB_SNAPSHOT });
        return;
      }
      const [snap, sessions] = await Promise.all([
        fetchActiveTabSnapshot(),
        fetchTabCastSessions(),
      ]);
      const currentSession = findCurrentTabSession(sessions, snap?.tabId);
      const nextSelected = resolveTargetDeviceForTab({
        tabId: snap?.tabId,
        devices: get().devices,
        fallbackSelected: get().selectedDevice,
        tabDeviceSelections: get().tabDeviceSelections,
        tabCastSessions: sessions,
      });
      set({
        tabSnapshot: snap,
        tabCastSessions: sessions,
        status: currentSession?.status ?? null,
        selectedDevice: nextSelected,
      });
    },

    async clearSniffed() {
      const snap = get().tabSnapshot;
      if (!snap) return;
      if (get().mockMode) {
        set({ tabSnapshot: { ...snap, media: [] } });
        return;
      }
      await clearTabSniffPool(snap.tabId);
      await get().refreshTabSnapshot();
      get().showToast("已清空当前页嗅探列表");
    },

    async refreshAll() {
      set({ checkingGateway: true });
      await get().refreshTabSnapshot();

      if (get().mockMode) {
        set({
          checkingGateway: false,
          gatewayOnline: true,
          gatewayError: null,
          devices: MOCK_DEVICES,
          selectedDevice: MOCK_DEVICES[0],
          lockedSingleDevice: MOCK_DEVICES.length === 1,
          status:
            findCurrentTabSession(get().tabCastSessions, get().tabSnapshot?.tabId)
              ?.status ?? MOCK_STATUS,
          history: MOCK_HISTORY,
          capabilities: MOCK_CAPABILITIES,
        });
        return;
      }

      try {
        await gatewayClient.health();
        const [devRes, histRes, sessions] = await Promise.all([
          gatewayClient.listDevices(),
          gatewayClient.listHistory(),
          fetchTabCastSessions(),
        ]);
        const currentTabId = get().tabSnapshot?.tabId;
        const currentSession = findCurrentTabSession(sessions, currentTabId);
        const selectedDevice = resolveTargetDeviceForTab({
          tabId: currentTabId,
          devices: devRes.devices,
          fallbackSelected: devRes.selected,
          tabDeviceSelections: get().tabDeviceSelections,
          tabCastSessions: sessions,
        });
        set({
          checkingGateway: false,
          gatewayOnline: true,
          gatewayError: null,
          devices: devRes.devices,
          selectedDevice,
          lockedSingleDevice:
            devRes.locked_single_device ?? devRes.devices.length === 1,
          tabCastSessions: sessions,
          status: currentSession?.status ?? null,
          history: histRes.items,
        });
        void saveCachedGatewayState({
          gatewayOnline: true,
          devices: devRes.devices,
          selectedDevice,
          status: currentSession?.status ?? null,
          activeTab: get().activeTab,
        });
      } catch (err) {
        set({
          checkingGateway: false,
          gatewayOnline: false,
          gatewayError: err instanceof Error ? err.message : "无法连接本地网关",
        });
        void saveCachedGatewayState({
          gatewayOnline: false,
          devices: get().devices,
          selectedDevice: get().selectedDevice,
          status: get().status,
          activeTab: get().activeTab,
        });
      }
    },

    async pollStatus() {
      if (get().mockMode || !get().gatewayOnline) return;
      try {
        const sessions = await fetchTabCastSessions();
        const currentTabId = get().tabSnapshot?.tabId;
        const currentSession = findCurrentTabSession(sessions, currentTabId);
        if (!currentSession) {
          set({ tabCastSessions: sessions, status: null });
          return;
        }
        const target =
          currentSession.deviceKey === "default"
            ? undefined
            : currentSession.deviceKey;
        const liveStatus = await gatewayClient.getStatus(target);
        set({
          tabCastSessions: sessions,
          status: liveStatus,
        });
      } catch {
        // silent during background poll
      }
    },

    async summonFloatingRemote() {
      const tabId = get().mockMode ? undefined : get().tabSnapshot?.tabId;
      const message: Record<string, unknown> = {
        type: "SHOW_FLOATING_REMOTE",
        expand: true,
      };
      if (typeof tabId === "number") {
        message.tabId = tabId;
      }
      await sendRuntimeMessageWithTimeout(message, 1000);
      if (get().surface === "popup" && typeof window !== "undefined") {
        window.close();
      }
    },
  };
}
