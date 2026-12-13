import type {
  DlnaDevice,
  PlaybackStatus,
  TabCastSessionInfo,
  TabSniffSnapshot,
} from "@sniffcast/shared";

export interface ExtensionSettings {
  gatewayUrl: string;
  mockMode: boolean;
}

export interface CachedGatewayState {
  selectedDevice: DlnaDevice | null;
  devices: DlnaDevice[];
  gatewayOnline: boolean;
  status?: PlaybackStatus | null;
  activeTab?: "sniff" | "magnet" | "remote";
}

const SETTINGS_KEY = "sniffcast_settings";
const CACHE_KEY = "sniffcast_cached_state";

export async function loadCachedGatewayState(): Promise<CachedGatewayState | null> {
  try {
    if (typeof chrome !== "undefined" && chrome.storage?.local) {
      const res = await chrome.storage.local.get(CACHE_KEY);
      const raw = res[CACHE_KEY];
      if (raw && typeof raw === "object") {
        const tab = raw.activeTab;
        return {
          selectedDevice: (raw.selectedDevice as DlnaDevice | null) ?? null,
          devices: Array.isArray(raw.devices) ? (raw.devices as DlnaDevice[]) : [],
          gatewayOnline: Boolean(raw.gatewayOnline),
          status: (raw.status as PlaybackStatus | null) ?? null,
          activeTab:
            tab === "sniff" || tab === "magnet" || tab === "remote"
              ? tab
              : undefined,
        };
      }
    }
  } catch {
    // ignore
  }
  return null;
}

export async function saveCachedGatewayState(
  state: CachedGatewayState
): Promise<void> {
  try {
    if (typeof chrome !== "undefined" && chrome.storage?.local) {
      await chrome.storage.local.set({ [CACHE_KEY]: state });
    }
  } catch {
    // ignore
  }
}

export async function loadExtensionSettings(): Promise<ExtensionSettings> {
  const fallback: ExtensionSettings = {
    gatewayUrl: "http://127.0.0.1:8000",
    mockMode: false,
  };
  try {
    if (typeof chrome !== "undefined" && chrome.storage?.local) {
      const res = await chrome.storage.local.get(SETTINGS_KEY);
      const raw = res[SETTINGS_KEY];
      if (raw && typeof raw === "object") {
        return {
          gatewayUrl:
            typeof raw.gatewayUrl === "string" && raw.gatewayUrl.trim()
              ? raw.gatewayUrl.trim()
              : fallback.gatewayUrl,
          mockMode: Boolean(raw.mockMode),
        };
      }
    }
  } catch {
    // ignore
  }
  return fallback;
}

export async function saveExtensionSettings(
  settings: ExtensionSettings
): Promise<void> {
  try {
    if (typeof chrome !== "undefined" && chrome.storage?.local) {
      await chrome.storage.local.set({ [SETTINGS_KEY]: settings });
    }
  } catch {
    // ignore
  }
}

export async function fetchActiveTabSnapshot(): Promise<TabSniffSnapshot | null> {
  try {
    if (typeof chrome === "undefined" || !chrome.runtime?.sendMessage) {
      return null;
    }
    const resp = await chrome.runtime.sendMessage({
      type: "GET_ACTIVE_TAB_SNAPSHOT",
    });
    if (resp && resp.ok && resp.data) {
      return resp.data as TabSniffSnapshot;
    }
    return null;
  } catch {
    return null;
  }
}

export async function fetchTabCastSessions(): Promise<TabCastSessionInfo[]> {
  try {
    if (typeof chrome === "undefined" || !chrome.runtime?.sendMessage) {
      return [];
    }
    const resp = await chrome.runtime.sendMessage({
      type: "GET_TAB_CAST_SESSIONS",
    });
    if (resp?.ok && Array.isArray(resp.sessions)) {
      return resp.sessions as TabCastSessionInfo[];
    }
    return [];
  } catch {
    return [];
  }
}

export async function clearTabSniffPool(tabId: number): Promise<void> {
  try {
    if (typeof chrome !== "undefined" && chrome.runtime?.sendMessage) {
      await chrome.runtime.sendMessage({
        type: "CLEAR_TAB_SNIFF",
        tabId,
      });
    }
  } catch {
    // ignore
  }
}

export async function fetchYouTubeCookies(): Promise<string | undefined> {
  try {
    if (typeof chrome === "undefined" || !chrome.runtime?.sendMessage) {
      return undefined;
    }
    const resp = await chrome.runtime.sendMessage({
      type: "GET_YOUTUBE_COOKIES",
    });
    if (resp?.ok && typeof resp.cookiesTxt === "string" && resp.cookiesTxt.trim()) {
      return resp.cookiesTxt;
    }
    return undefined;
  } catch {
    return undefined;
  }
}

export async function openSidePanelFromPopup(): Promise<boolean> {
  try {
    if (
      typeof chrome !== "undefined" &&
      chrome.sidePanel?.open &&
      chrome.tabs?.query
    ) {
      const [tab] = await chrome.tabs.query({
        active: true,
        currentWindow: true,
      });
      if (tab?.windowId != null) {
        await chrome.sidePanel.open({ windowId: tab.windowId });
        return true;
      }
    }
  } catch {
    // ignore
  }
  return false;
}
