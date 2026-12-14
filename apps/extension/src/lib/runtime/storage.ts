import { storage } from "wxt/utils/storage";
import { THEME_STORAGE_KEY, loadLocalTheme, saveLocalTheme } from "@sniffcast/ui/theme";
import {
  DEFAULT_GATEWAY_URL,
  isThemeMode,
  normalizeGatewayUrl,
  type ActiveCastJob,
  type DlnaDevice,
  type PlaybackStatus,
  type SniffedMedia,
  type ThemeMode,
} from "@sniffcast/shared";
import {
  normalizeRemoteSessionsState,
  type RemoteSessionsState,
} from "@/lib/remoteSessions";

export type CachedMainTab = "sniff" | "magnet" | "remote";

export interface ExtensionSettings {
  gatewayUrl: string;
  mockMode: boolean;
}

export interface CachedGatewayState {
  selectedDevice: DlnaDevice | null;
  devices: DlnaDevice[];
  gatewayOnline: boolean;
  status?: PlaybackStatus | null;
  activeTab?: CachedMainTab;
}

export const SNIFF_TAB_PREFIX = "sniff_tab_";

const settingsItem = storage.defineItem<Partial<ExtensionSettings>>("local:sniffcast_settings");
const gatewayCacheItem = storage.defineItem<Partial<CachedGatewayState>>(
  "local:sniffcast_cached_state"
);
export const themeItem = storage.defineItem<ThemeMode>(`local:${THEME_STORAGE_KEY}`);
const activeCastJobItem = storage.defineItem<ActiveCastJob>(
  "session:sniffcast_active_cast_job"
);
const remoteSessionsItem = storage.defineItem<RemoteSessionsState>(
  "session:sniffcast_remote_sessions"
);

function sniffTabKey(tabId: number) {
  return `session:${SNIFF_TAB_PREFIX}${tabId}` as const;
}

async function safely<T>(task: () => Promise<T>, fallback: T): Promise<T> {
  try {
    return await task();
  } catch {
    return fallback;
  }
}

export async function loadSavedTheme(): Promise<ThemeMode> {
  const saved = await safely(() => themeItem.getValue(), null);
  return isThemeMode(saved) ? saved : loadLocalTheme();
}

export async function saveTheme(mode: ThemeMode): Promise<void> {
  saveLocalTheme(mode);
  await safely(() => themeItem.setValue(mode), undefined);
}

export async function loadExtensionSettings(): Promise<ExtensionSettings> {
  const raw = await safely(() => settingsItem.getValue(), null);
  const gatewayUrl =
    typeof raw?.gatewayUrl === "string" ? normalizeGatewayUrl(raw.gatewayUrl) : "";
  return {
    gatewayUrl: gatewayUrl || DEFAULT_GATEWAY_URL,
    mockMode: Boolean(raw?.mockMode),
  };
}

export async function saveExtensionSettings(settings: ExtensionSettings): Promise<void> {
  await safely(() => settingsItem.setValue(settings), undefined);
}

export async function getConfiguredGatewayUrl(): Promise<string> {
  return (await loadExtensionSettings()).gatewayUrl;
}

export async function loadCachedGatewayState(): Promise<CachedGatewayState | null> {
  const raw = await safely(() => gatewayCacheItem.getValue(), null);
  if (!raw || typeof raw !== "object") return null;
  const tab = raw.activeTab;
  return {
    selectedDevice: raw.selectedDevice ?? null,
    devices: Array.isArray(raw.devices) ? raw.devices : [],
    gatewayOnline: Boolean(raw.gatewayOnline),
    status: raw.status ?? null,
    activeTab: tab === "sniff" || tab === "magnet" || tab === "remote" ? tab : undefined,
  };
}

export async function saveCachedGatewayState(state: CachedGatewayState): Promise<void> {
  await safely(() => gatewayCacheItem.setValue(state), undefined);
}

/** Merge the latest playback status into the cached popup snapshot (background side). */
export async function mergeCachedGatewayStatus(status: PlaybackStatus): Promise<void> {
  const existing = (await safely(() => gatewayCacheItem.getValue(), null)) ?? {};
  await safely(
    () =>
      gatewayCacheItem.setValue({
        ...existing,
        gatewayOnline: true,
        status,
        selectedDevice: status.device ?? existing.selectedDevice ?? null,
      }),
    undefined
  );
}

export function loadStoredCastJob(): Promise<ActiveCastJob | null> {
  return safely(() => activeCastJobItem.getValue(), null);
}

export async function saveStoredCastJob(job: ActiveCastJob | null): Promise<void> {
  await safely(
    () => (job ? activeCastJobItem.setValue(job) : activeCastJobItem.removeValue()),
    undefined
  );
}

export async function loadRemoteSessions(): Promise<RemoteSessionsState> {
  return normalizeRemoteSessionsState(
    await safely(() => remoteSessionsItem.getValue(), null)
  );
}

export async function saveRemoteSessions(state: RemoteSessionsState): Promise<void> {
  await safely(() => remoteSessionsItem.setValue(state), undefined);
}

export async function loadTabMedia(tabId: number): Promise<SniffedMedia[]> {
  const list = await safely(() => storage.getItem<SniffedMedia[]>(sniffTabKey(tabId)), null);
  return Array.isArray(list) ? list : [];
}

/** Throws on storage failure so the per-tab mutation queue can surface it. */
export async function saveTabMediaList(tabId: number, items: SniffedMedia[]): Promise<void> {
  await storage.setItem(sniffTabKey(tabId), items);
}

export async function removeTabMedia(tabId: number): Promise<void> {
  await safely(() => storage.removeItem(sniffTabKey(tabId)), undefined);
}
