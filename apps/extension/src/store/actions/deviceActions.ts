import type { GatewayClient } from "@sniffcast/shared";
import {
  consumeExtensionPendingCast,
  resolveTargetDeviceForTab,
} from "../deviceGate.ts";
import type { AppState, StoreGet, StoreSet } from "../storeTypes.ts";

type DeviceActionKeys =
  | "scanDevices"
  | "selectDevice"
  | "addDevice"
  | "removeDevice"
  | "loadCapabilities"
  | "loadGatewayConfig"
  | "saveGatewayConfig";

export interface DeviceActionDeps {
  gatewayClient: Pick<
    GatewayClient,
    | "scanDevices"
    | "selectDevice"
    | "listDevices"
    | "addDevice"
    | "removeDevice"
    | "getCapabilities"
    | "getConfig"
    | "updateConfig"
  >;
  persistGatewayCache: (
    state: Pick<
      AppState,
      "gatewayOnline" | "devices" | "selectedDevice" | "status" | "activeTab"
    >,
    overrides?: Partial<
      Pick<
        AppState,
        "gatewayOnline" | "devices" | "selectedDevice" | "status" | "activeTab"
      >
    >
  ) => void;
}

export function createDeviceActions(
  set: StoreSet,
  get: StoreGet,
  deps: DeviceActionDeps
): Pick<AppState, DeviceActionKeys> {
  const { gatewayClient, persistGatewayCache } = deps;
  let inFlightScan: Promise<void> | null = null;
  let inFlightScanSilent = false;
  let scanSeq = 0;

  return {
    async scanDevices(options) {
      const silent = Boolean(options?.silent);
      while (inFlightScan) {
        const wasSilent = inFlightScanSilent;
        await inFlightScan;
        if (silent || !wasSilent) {
          if (!silent && get().selectedDevice) {
            void consumeExtensionPendingCast(set, get, { onlyWhenSelecting: true });
          }
          return;
        }
      }

      let shouldConsume = false;
      const mySeq = ++scanSeq;
      inFlightScanSilent = silent;
      const task = (async () => {
        set({ scanning: true });
        try {
          const res = await gatewayClient.scanDevices(
            undefined,
            silent ? { auto: true } : undefined
          );
          const selectedDevice = resolveTargetDeviceForTab({
            tabId: get().tabSnapshot?.tabId,
            devices: res.devices,
            fallbackSelected: res.selected,
            tabDeviceSelections: get().tabDeviceSelections,
            tabCastSessions: get().tabCastSessions,
          });
          set({
            gatewayOnline: true,
            gatewayError: null,
            devices: res.devices,
            selectedDevice,
          });
          persistGatewayCache(get(), {
            gatewayOnline: true,
            devices: res.devices,
            selectedDevice,
          });
          if (!silent) {
            if (res.devices.length > 0) {
              get().showToast(`发现 ${res.devices.length} 台 DLNA 设备`, "success");
            } else {
              get().showToast(
                "未搜到电视，请确认电视已开机并连同一 Wi-Fi",
                "error"
              );
            }
          }
          shouldConsume = Boolean(selectedDevice);
        } catch (err) {
          if (!silent) {
            get().showToast(
              err instanceof Error ? err.message : "扫描失败",
              "error"
            );
          }
        } finally {
          set({ scanning: false });
          if (scanSeq === mySeq) {
            inFlightScan = null;
            inFlightScanSilent = false;
          }
        }
      })();

      inFlightScan = task;
      await task;
      if (shouldConsume) {
        void consumeExtensionPendingCast(set, get, { onlyWhenSelecting: true });
      }
    },

    async selectDevice(target) {
      const currentTabId = get().tabSnapshot?.tabId;
      let shouldConsume = false;
      set({ busyAction: "select_device" });
      try {
        const res = await gatewayClient.selectDevice(target);
        const devList = await gatewayClient.listDevices();
        set((s) => ({
          selectedDevice: res.selected,
          devices: devList.devices,
          tabDeviceSelections:
            typeof currentTabId === "number"
              ? { ...s.tabDeviceSelections, [currentTabId]: res.selected.location }
              : s.tabDeviceSelections,
        }));
        persistGatewayCache(get(), {
          gatewayOnline: true,
          devices: devList.devices,
          selectedDevice: res.selected,
        });
        get().showToast(`已切换当前标签目标设备：${res.selected.name}`, "success");
        shouldConsume = true;
      } catch (err) {
        get().showToast(
          err instanceof Error ? err.message : "连接设备失败",
          "error"
        );
      } finally {
        set({ busyAction: null });
      }
      if (shouldConsume) {
        void consumeExtensionPendingCast(set, get, { onlyWhenSelecting: true });
      }
    },

    async addDevice(target) {
      const clean = target.trim();
      if (!clean) {
        get().showToast("请输入电视 IP 或 UPnP 描述 XML 地址", "error");
        return false;
      }
      const currentTabId = get().tabSnapshot?.tabId;
      let shouldConsume = false;
      let added = false;

      set({ busyAction: "add_device" });
      get().showToast("正在探测并添加设备...", "loading");
      try {
        const res = await gatewayClient.addDevice(clean);
        const nextSelected = res.device ?? res.selected;
        set((s) => ({
          devices: res.devices,
          selectedDevice: nextSelected,
          tabDeviceSelections:
            typeof currentTabId === "number" && nextSelected
              ? {
                  ...s.tabDeviceSelections,
                  [currentTabId]: nextSelected.location,
                }
              : s.tabDeviceSelections,
        }));
        persistGatewayCache(get(), {
          gatewayOnline: true,
          devices: res.devices,
          selectedDevice: nextSelected,
        });
        get().showToast(`已添加并连接 ${res.device.name}`, "success");
        shouldConsume = Boolean(nextSelected);
        added = true;
      } catch (err) {
        get().showToast(
          err instanceof Error ? err.message : "添加设备失败",
          "error"
        );
      } finally {
        set({ busyAction: null });
      }
      if (shouldConsume) {
        void consumeExtensionPendingCast(set, get, { onlyWhenSelecting: true });
      }
      return added;
    },

    async removeDevice(target) {
      set({ busyAction: "remove_device" });
      try {
        const res = await gatewayClient.removeDevice(target);
        set({
          devices: res.devices,
          selectedDevice: res.selected,
        });
        persistGatewayCache(get(), {
          gatewayOnline: true,
          devices: res.devices,
          selectedDevice: res.selected,
        });
        get().showToast("已移除设备");
      } catch (err) {
        get().showToast(
          err instanceof Error ? err.message : "移除设备失败",
          "error"
        );
      } finally {
        set({ busyAction: null });
      }
    },

    async loadCapabilities(refresh = true) {
      set({ loadingCaps: true });
      try {
        const caps = await gatewayClient.getCapabilities(refresh);
        set({ capabilities: caps });
      } catch (err) {
        get().showToast(
          err instanceof Error ? err.message : "获取解码能力失败",
          "error"
        );
      } finally {
        set({ loadingCaps: false });
      }
    },

    async loadGatewayConfig() {
      try {
        const cfg = await gatewayClient.getConfig();
        set({ gatewayConfig: cfg });
      } catch {
        // ignore
      }
    },

    async saveGatewayConfig(patch) {
      try {
        const cfg = await gatewayClient.updateConfig(patch);
        set({ gatewayConfig: cfg });
        get().showToast("后端网关配置已保存", "success");
      } catch (err) {
        get().showToast(
          err instanceof Error ? err.message : "保存失败",
          "error"
        );
      }
    },
  };
}
