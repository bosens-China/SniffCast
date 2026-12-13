import {
  MOCK_CAPABILITIES,
  MOCK_DEVICES,
  MOCK_STATUS,
  type DlnaDevice,
} from "@sniffcast/shared";
import { saveCachedGatewayState } from "@/lib/bridge";
import { gatewayClient, resolveTargetDeviceForTab } from "./storeHelpers";
import type { AppState, StoreGet, StoreSet } from "./storeTypes";

type DeviceActionKeys =
  | "scanDevices"
  | "selectDevice"
  | "addDevice"
  | "removeDevice"
  | "loadCapabilities"
  | "loadGatewayConfig"
  | "saveGatewayConfig";

export function createDeviceActions(
  set: StoreSet,
  get: StoreGet
): Pick<AppState, DeviceActionKeys> {
  return {
    async scanDevices() {
      if (get().mockMode) {
        set({ scanning: true });
        await new Promise((r) => setTimeout(r, 450));
        const selectedDevice = resolveTargetDeviceForTab({
          tabId: get().tabSnapshot?.tabId,
          devices: MOCK_DEVICES,
          fallbackSelected: MOCK_DEVICES[0],
          tabDeviceSelections: get().tabDeviceSelections,
          tabCastSessions: get().tabCastSessions,
        });
        set({
          scanning: false,
          devices: MOCK_DEVICES,
          selectedDevice,
          lockedSingleDevice: MOCK_DEVICES.length === 1,
        });
        get().showToast("模拟扫描完成：已发现 2 台 DLNA 设备", "success");
        return;
      }

      set({ scanning: true });
      try {
        const res = await gatewayClient.scanDevices();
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
          lockedSingleDevice:
            res.locked_single_device ?? res.devices.length === 1,
        });
        void saveCachedGatewayState({
          gatewayOnline: true,
          devices: res.devices,
          selectedDevice,
          status: get().status,
          activeTab: get().activeTab,
        });
        if (res.devices.length > 0) {
          get().showToast(`发现 ${res.devices.length} 台 DLNA 设备`, "success");
        } else {
          get().showToast(
            "未搜到电视，请确认电视已开机并连同一 Wi-Fi",
            "error"
          );
        }
      } catch (err) {
        get().showToast(
          err instanceof Error ? err.message : "扫描失败",
          "error"
        );
      } finally {
        set({ scanning: false });
      }
    },

    async selectDevice(target) {
      const currentTabId = get().tabSnapshot?.tabId;
      if (get().mockMode) {
        const currentDevices =
          get().devices.length > 0 ? get().devices : MOCK_DEVICES;
        const found =
          currentDevices.find(
            (d) => d.location === target || d.udn === target
          ) || currentDevices[0];
        set((s) => ({
          selectedDevice: found,
          tabDeviceSelections:
            typeof currentTabId === "number"
              ? { ...s.tabDeviceSelections, [currentTabId]: found.location }
              : s.tabDeviceSelections,
        }));
        get().showToast(`已切换至 ${found.name}`, "success");
        return;
      }

      set({ busyAction: "select_device" });
      try {
        const res = await gatewayClient.selectDevice(target);
        const devList = await gatewayClient.listDevices();
        set((s) => ({
          selectedDevice: res.selected,
          devices: devList.devices,
          lockedSingleDevice:
            devList.locked_single_device ?? devList.devices.length === 1,
          tabDeviceSelections:
            typeof currentTabId === "number"
              ? { ...s.tabDeviceSelections, [currentTabId]: res.selected.location }
              : s.tabDeviceSelections,
        }));
        void saveCachedGatewayState({
          gatewayOnline: true,
          devices: devList.devices,
          selectedDevice: res.selected,
          status: get().status,
          activeTab: get().activeTab,
        });
        get().showToast(`已切换当前标签目标设备：${res.selected.name}`, "success");
      } catch (err) {
        get().showToast(
          err instanceof Error ? err.message : "连接设备失败",
          "error"
        );
      } finally {
        set({ busyAction: null });
      }
    },

    async addDevice(target) {
      const clean = target.trim();
      if (!clean) {
        get().showToast("请输入电视 IP 或 UPnP 描述 XML 地址", "error");
        return false;
      }
      const currentTabId = get().tabSnapshot?.tabId;

      if (get().mockMode) {
        const isUrl = /^https?:\/\//i.test(clean);
        const ipMatch = clean.match(/\b(\d{1,3}(?:\.\d{1,3}){3})\b/);
        const ip = ipMatch?.[1] || clean;
        const location = isUrl ? clean : `http://${ip}:49152/description.xml`;
        const added: DlnaDevice = {
          udn: `uuid:manual-${ip.replace(/\./g, "-")}`,
          name: `手动电视 (${ip})`,
          model_name: "DLNA Renderer",
          manufacturer: "Manual",
          location,
          ip,
          has_av_transport: true,
          has_rendering_control: true,
          preferred: false,
          manual: true,
        };
        const existing = get().devices.filter((d) => d.location !== location);
        const nextDevices = [...existing, added];
        set((s) => ({
          devices: nextDevices,
          selectedDevice: added,
          lockedSingleDevice: nextDevices.length === 1,
          tabDeviceSelections:
            typeof currentTabId === "number"
              ? { ...s.tabDeviceSelections, [currentTabId]: added.location }
              : s.tabDeviceSelections,
        }));
        get().showToast(`已添加并连接 ${added.name}`, "success");
        return true;
      }

      set({ busyAction: "add_device" });
      get().showToast("正在探测并添加设备...", "loading");
      try {
        const res = await gatewayClient.addDevice(clean);
        const nextSelected = res.device ?? res.selected;
        set((s) => ({
          devices: res.devices,
          selectedDevice: nextSelected,
          lockedSingleDevice:
            res.locked_single_device ?? res.devices.length === 1,
          tabDeviceSelections:
            typeof currentTabId === "number" && nextSelected
              ? {
                  ...s.tabDeviceSelections,
                  [currentTabId]: nextSelected.location,
                }
              : s.tabDeviceSelections,
        }));
        void saveCachedGatewayState({
          gatewayOnline: true,
          devices: res.devices,
          selectedDevice: nextSelected,
          status: get().status,
          activeTab: get().activeTab,
        });
        get().showToast(`已添加并连接 ${res.device.name}`, "success");
        return true;
      } catch (err) {
        get().showToast(
          err instanceof Error ? err.message : "添加设备失败",
          "error"
        );
        return false;
      } finally {
        set({ busyAction: null });
      }
    },

    async removeDevice(target) {
      if (get().mockMode) {
        const nextDevices = get().devices.filter(
          (d) => d.location !== target && d.udn !== target
        );
        const currentSelected = get().selectedDevice;
        const nextSelected =
          currentSelected &&
          currentSelected.location !== target &&
          currentSelected.udn !== target
            ? currentSelected
            : (nextDevices[0] ?? null);
        set({
          devices: nextDevices,
          selectedDevice: nextSelected,
          lockedSingleDevice: nextDevices.length === 1,
        });
        get().showToast("已移除手动设备");
        return;
      }

      set({ busyAction: "remove_device" });
      try {
        const res = await gatewayClient.removeDevice(target);
        set({
          devices: res.devices,
          selectedDevice: res.selected,
          lockedSingleDevice:
            res.locked_single_device ?? res.devices.length === 1,
        });
        void saveCachedGatewayState({
          gatewayOnline: true,
          devices: res.devices,
          selectedDevice: res.selected,
          status: get().status,
          activeTab: get().activeTab,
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
      if (get().mockMode) {
        set({ capabilities: MOCK_CAPABILITIES });
        return;
      }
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
      if (get().mockMode) return;
      try {
        const cfg = await gatewayClient.getConfig();
        set({ gatewayConfig: cfg });
      } catch {
        // ignore
      }
    },

    async saveGatewayConfig(patch) {
      if (get().mockMode) {
        get().showToast("预览模式下不修改后端配置");
        return;
      }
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

export const MOCK_PLAYBACK_FALLBACK = MOCK_STATUS;
