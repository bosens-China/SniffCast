import { create } from "zustand";
import {
  DEFAULT_GATEWAY_URL,
  THEME_MODE_LABELS,
  normalizeGatewayUrl,
  type ThemeMode,
} from "@sniffcast/shared";
import {
  clearCastJob as clearBackgroundCastJob,
  fetchActiveCastJob,
  fetchTabCastSessions,
  hasExtensionRuntime,
} from "@/lib/runtime/bridge";
import {
  loadPopupState,
  loadSavedTheme,
  saveGatewayUrl,
  saveTheme,
} from "@/lib/runtime/storage";
import { applyTheme } from "@sniffcast/ui/theme";
import { createCastActions } from "./actions/castActions";
import { createDeviceActions } from "./actions/deviceActions";
import { createSyncActions } from "./actions/syncActions";
import { cancelExtensionPendingCast } from "./deviceGate";
import {
  findCurrentTabSession,
  gatewayClient,
  normalizeMainTab,
  persistGatewayCacheFromState,
  resolveTargetDeviceForTab,
  shouldEmitCastNotice,
} from "./storeHelpers";
import type { AppState, AppSurface, MainTab } from "./storeTypes";

export type { AppSurface, MainTab };

let toastCounter = 0;

export const useAppStore = create<AppState>((set, get) => ({
  initialized: false,
  surface: "popup",
  checkingGateway: true,
  gatewayUrl: DEFAULT_GATEWAY_URL,
  gatewayOnline: false,
  gatewayError: null,
  theme: "system",
  activeTab: "sniff",
  settingsOpen: false,

  devices: [],
  selectedDevice: null,
  tabDeviceSelections: {},
  scanning: false,
  pendingCast: null,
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

  cancelPendingCast() {
    cancelExtensionPendingCast(set);
  },

  setSurface(surface) {
    set({ surface });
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
    await clearBackgroundCastJob();
  },

  async syncActiveCastJob() {
    if (!hasExtensionRuntime()) return;
    const job = await fetchActiveCastJob();
    if (job?.status === "error") {
      set({ activeCastJob: null });
      if (shouldEmitCastNotice(`err:${job.id}`)) {
        get().showToast(`投屏失败：${job.error || "未知错误"}`, "error");
      }
      await clearBackgroundCastJob();
      return;
    }
    set({ activeCastJob: job });
  },

  async syncTabCastSessions() {
    if (!hasExtensionRuntime()) return;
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
        activeCastJob: nextJob?.status === "casting" ? nextJob : null,
        ...(isCurrentTab ? { busyAction: null, status: nextStatus, selectedDevice } : {}),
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
      return;
    }

    if (nextJob?.status === "casting") {
      set({ activeCastJob: nextJob });
      return;
    }

    if (nextJob?.status === "error") {
      const currentActive = get().activeCastJob;
      const otherJobCasting =
        currentActive?.status === "casting" && currentActive.id !== nextJob.id;
      const currentTabId = get().tabSnapshot?.tabId;
      const isCurrentTab =
        msg.tabId === undefined ||
        currentTabId === undefined ||
        msg.tabId === currentTabId;
      set({
        ...(otherJobCasting ? {} : { activeCastJob: null }),
        ...(isCurrentTab ? { busyAction: null } : {}),
      });
      if (shouldEmitCastNotice(`err:${nextJob.id}`)) {
        get().showToast(`投屏失败：${nextJob.error || "未知错误"}`, "error");
      }
      if (!otherJobCasting) {
        void clearBackgroundCastJob();
      }
      return;
    }

    set({ activeCastJob: null });
  },

  setActiveTab(tab) {
    const cleanTab = normalizeMainTab(tab);
    set({ activeTab: cleanTab });
    persistGatewayCacheFromState(get(), { activeTab: cleanTab });
  },

  setSettingsOpen(open) {
    set({ settingsOpen: open });
    if (open && get().gatewayOnline) {
      void get().loadGatewayConfig();
    }
  },

  async setTheme(mode) {
    set({ theme: mode });
    applyTheme(mode);
    await saveTheme(mode);
  },

  async cycleTheme() {
    const order: ThemeMode[] = ["system", "light", "dark"];
    const next = order[(order.indexOf(get().theme) + 1) % order.length];
    await get().setTheme(next);
    get().showToast(`主题已切换：${THEME_MODE_LABELS[next]}`);
  },

  async setGatewayUrl(url) {
    const clean = normalizeGatewayUrl(url) || DEFAULT_GATEWAY_URL;
    gatewayClient.setBaseUrl(clean);
    set({ gatewayUrl: clean });
    await saveGatewayUrl(clean);
    await get().refreshAll();
  },

  async init() {
    if (get().initialized) return;
    const [theme, cached] = await Promise.all([
      loadSavedTheme(),
      loadPopupState(),
    ]);
    applyTheme(theme);
    gatewayClient.setBaseUrl(cached.gatewayUrl);

    set({
      ...cached,
      activeTab: normalizeMainTab(cached.activeTab),
      theme,
      initialized: true,
      checkingGateway: true,
    });

    await Promise.all([
      get().syncActiveCastJob(),
      get().syncTabCastSessions(),
      get().refreshAll(),
    ]);
  },

  ...createSyncActions(set, get),
  ...createDeviceActions(set, get, {
    gatewayClient,
    persistGatewayCache: persistGatewayCacheFromState,
  }),
  ...createCastActions(set, get),
}));
