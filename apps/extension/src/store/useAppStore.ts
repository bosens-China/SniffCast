import { create } from "zustand";
import type { ActiveCastJob, ThemeMode } from "@sniffcast/shared";
import {
  fetchTabCastSessions,
  loadCachedGatewayState,
  loadExtensionSettings,
  saveCachedGatewayState,
  saveExtensionSettings,
} from "@/lib/bridge";
import { applyTheme, loadSavedTheme, saveTheme } from "@/lib/theme";
import { createCastActions } from "./castActions";
import { createDeviceActions } from "./deviceActions";
import {
  findCurrentTabSession,
  gatewayClient,
  hasExtensionRuntime,
  normalizeMainTab,
  resolveTargetDeviceForTab,
  sendRuntimeMessageWithTimeout,
  shouldEmitCastNotice,
} from "./storeHelpers";
import type { AppState, AppSurface, MainTab } from "./storeTypes";
import { createSyncActions } from "./syncActions";

export type { AppSurface, MainTab };

let toastCounter = 0;

export const useAppStore = create<AppState>((set, get) => ({
  initialized: false,
  surface: "popup",
  checkingGateway: true,
  gatewayUrl: "http://127.0.0.1:8000",
  gatewayOnline: false,
  gatewayError: null,
  mockMode: false,
  theme: "system",
  activeTab: "sniff",
  settingsOpen: false,
  onCastSuccess: null,

  devices: [],
  selectedDevice: null,
  tabDeviceSelections: {},
  lockedSingleDevice: false,
  scanning: false,
  capabilities: null,
  loadingCaps: false,
  gatewayConfig: null,

  status: null,
  tabCastSessions: [],
  history: [],
  tabSnapshot: null,

  busyAction: null,
  activeCastJob: null,
  magnetFilesByHash: {},
  youtubeHeightsById: {},
  inspectingYouTubeId: null,
  toast: null,

  setSurface(surface) {
    set({ surface });
  },

  setOnCastSuccess(handler) {
    set({ onCastSuccess: handler });
  },

  showToast(text, tone = "info") {
    const id = ++toastCounter;
    set({ toast: { id, text, tone } });
    if (tone === "loading") return;
    const duration = tone === "error" ? 5000 : tone === "success" ? 3500 : 2800;
    setTimeout(() => {
      if (get().toast?.id === id) set({ toast: null });
    }, duration);
  },

  async clearCastJob() {
    set({ activeCastJob: null });
    await sendRuntimeMessageWithTimeout({ type: "CLEAR_CAST_JOB" }, 800);
  },

  async syncActiveCastJob() {
    if (!hasExtensionRuntime() || get().mockMode) return;
    try {
      const resp = (await chrome.runtime.sendMessage({
        type: "GET_ACTIVE_CAST_JOB",
      })) as { ok?: boolean; job?: ActiveCastJob | null } | undefined;
      if (!resp?.ok) return;
      const job = resp.job ?? null;
      if (job?.status === "error") {
        set({ activeCastJob: null });
        if (shouldEmitCastNotice(`err:${job.id}`)) {
          get().showToast(`投屏失败：${job.error || "未知错误"}`, "error");
        }
        await sendRuntimeMessageWithTimeout({ type: "CLEAR_CAST_JOB" }, 800);
        return;
      }
      set({ activeCastJob: job });
    } catch {
      // ignore outside extension runtime
    }
  },

  async syncTabCastSessions() {
    if (!hasExtensionRuntime() || get().mockMode) return;
    const sessions = await fetchTabCastSessions();
    get().handleCastSessionsUpdated(sessions);
  },

  handleCastSessionsUpdated(sessions) {
    const currentTabId = get().tabSnapshot?.tabId;
    const currentSession = findCurrentTabSession(sessions, currentTabId);
    const nextSelected = resolveTargetDeviceForTab({
      tabId: currentTabId,
      devices: get().devices,
      fallbackSelected: get().selectedDevice,
      tabDeviceSelections: get().tabDeviceSelections,
      tabCastSessions: sessions,
    });
    set({
      tabCastSessions: sessions,
      status: currentSession?.status ?? null,
      selectedDevice: nextSelected,
    });
  },

  handleCastJobUpdated(msg) {
    const nextJob = msg.job ?? null;
    if (nextJob?.status === "casting") {
      set({ activeCastJob: nextJob });
      return;
    }

    if (nextJob?.status === "error") {
      set({ activeCastJob: null, busyAction: null });
      if (shouldEmitCastNotice(`err:${nextJob.id}`)) {
        get().showToast(`投屏失败：${nextJob.error || "未知错误"}`, "error");
      }
      void sendRuntimeMessageWithTimeout({ type: "CLEAR_CAST_JOB" }, 800);
      return;
    }

    const nextStatus = msg.status ?? null;
    if (nextStatus) {
      const currentTabId = get().tabSnapshot?.tabId;
      const isCurrentTab =
        msg.tabId === undefined ||
        currentTabId === undefined ||
        msg.tabId === currentTabId;
      const selectedDevice = isCurrentTab
        ? (nextStatus.device ?? get().selectedDevice)
        : get().selectedDevice;
      set({
        activeCastJob: null,
        busyAction: null,
        ...(isCurrentTab ? { status: nextStatus, selectedDevice } : {}),
      });
      void get().syncTabCastSessions();
      const label = msg.completedTitle
        ? `投屏成功 · ${msg.completedTitle}`
        : "投屏成功 · 已推送至电视";
      if (
        shouldEmitCastNotice(
          `ok:${msg.completedTitle || ""}:${nextStatus.media?.url || ""}`
        )
      ) {
        get().showToast(label, "success");
      }
      get().onCastSuccess?.();
      return;
    }

    set({ activeCastJob: null });
  },

  setActiveTab(tab) {
    const cleanTab = normalizeMainTab(tab);
    set({ activeTab: cleanTab });
    void saveCachedGatewayState({
      gatewayOnline: get().gatewayOnline,
      devices: get().devices,
      selectedDevice: get().selectedDevice,
      status: get().status,
      activeTab: cleanTab,
    });
  },

  setSettingsOpen(open) {
    set({ settingsOpen: open });
    if (open && get().gatewayOnline && !get().mockMode) {
      void get().loadGatewayConfig();
    }
  },

  async setTheme(mode) {
    set({ theme: mode });
    await saveTheme(mode);
  },

  async cycleTheme() {
    const order: ThemeMode[] = ["system", "light", "dark"];
    const next = order[(order.indexOf(get().theme) + 1) % order.length];
    await get().setTheme(next);
    const label =
      next === "system" ? "跟随系统" : next === "dark" ? "暗色模式" : "浅色模式";
    get().showToast(`主题已切换：${label}`);
  },

  async setGatewayUrl(url) {
    const clean = url.trim().replace(/\/+$/, "") || "http://127.0.0.1:8000";
    gatewayClient.setBaseUrl(clean);
    set({ gatewayUrl: clean });
    await saveExtensionSettings({
      gatewayUrl: clean,
      mockMode: get().mockMode,
    });
    await get().refreshAll();
  },

  async setMockMode(enabled) {
    set({ mockMode: enabled });
    await saveExtensionSettings({
      gatewayUrl: get().gatewayUrl,
      mockMode: enabled,
    });
    await get().refreshAll();
    get().showToast(enabled ? "已开启前端模拟预览模式" : "已切回真实本地网关模式");
  },

  async init() {
    if (get().initialized) return;
    const [theme, settings, cached] = await Promise.all([
      loadSavedTheme(),
      loadExtensionSettings(),
      loadCachedGatewayState(),
    ]);
    applyTheme(theme);
    gatewayClient.setBaseUrl(settings.gatewayUrl);

    const migratedTab = normalizeMainTab(cached?.activeTab);
    if (cached && cached.activeTab && cached.activeTab !== migratedTab) {
      void saveCachedGatewayState({ ...cached, activeTab: migratedTab });
    }

    set({
      theme,
      gatewayUrl: settings.gatewayUrl,
      mockMode: settings.mockMode,
      initialized: true,
      checkingGateway: true,
      ...(cached
        ? {
            gatewayOnline: cached.gatewayOnline,
            devices: cached.devices,
            selectedDevice: cached.selectedDevice,
            lockedSingleDevice: cached.devices.length === 1,
            activeTab: migratedTab,
          }
        : {}),
    });

    await Promise.all([
      get().syncActiveCastJob(),
      get().syncTabCastSessions(),
      get().refreshAll(),
    ]);
  },

  ...createSyncActions(set, get),
  ...createDeviceActions(set, get),
  ...createCastActions(set, get),
}));
