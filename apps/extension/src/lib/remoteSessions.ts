import type {
  DlnaDevice,
  FloatingRemotePayload,
  PlaybackStatus,
  TabCastSessionInfo,
} from "@sniffcast/shared";

export const CAST_STARTUP_GRACE_MS = 12_000;

export const ACTIVE_TRANSPORT_STATES = new Set([
  "PLAYING",
  "PAUSED_PLAYBACK",
  "TRANSITIONING",
  "BUFFERING",
  "LOADING",
]);

export interface TabCastSession {
  tabId: number;
  deviceKey: string;
  visible: boolean;
  expanded: boolean;
  status: PlaybackStatus;
  gatewayOnline: boolean;
  lastCastStartedAt?: number;
}

export interface RemoteSessionsState {
  byTab: Record<number, TabCastSession>;
}

export function createEmptyRemoteSessionsState(): RemoteSessionsState {
  return { byTab: {} };
}

export function normalizeRemoteSessionsState(raw: unknown): RemoteSessionsState {
  if (!raw || typeof raw !== "object") {
    return createEmptyRemoteSessionsState();
  }
  const maybeByTab = (raw as { byTab?: unknown }).byTab;
  if (!maybeByTab || typeof maybeByTab !== "object") {
    return createEmptyRemoteSessionsState();
  }
  const byTab: Record<number, TabCastSession> = {};
  for (const [key, val] of Object.entries(maybeByTab as Record<string, unknown>)) {
    const tabId = Number(key);
    if (!Number.isInteger(tabId) || tabId < 0 || !val || typeof val !== "object") {
      continue;
    }
    const item = val as Partial<TabCastSession>;
    if (!item.status || typeof item.deviceKey !== "string") {
      continue;
    }
    byTab[tabId] = {
      tabId,
      deviceKey: item.deviceKey,
      visible: Boolean(item.visible),
      expanded: Boolean(item.expanded),
      status: item.status,
      gatewayOnline: item.gatewayOnline !== false,
      lastCastStartedAt:
        typeof item.lastCastStartedAt === "number" ? item.lastCastStartedAt : undefined,
    };
  }
  return { byTab };
}

export function resolveDeviceKey(
  device?: DlnaDevice | null,
  fallback?: string
): string {
  const loc = device?.location?.trim();
  if (loc) return loc;
  const udn = device?.udn?.trim();
  if (udn) return udn;
  const fb = fallback?.trim();
  if (fb) return fb;
  return "default";
}

/** Gateway `device_target` for a session device key (`"default"` means the gateway's selection). */
export function deviceKeyToTarget(deviceKey?: string | null): string | undefined {
  return deviceKey && deviceKey !== "default" ? deviceKey : undefined;
}

export function isWithinStartupGrace(
  session: TabCastSession,
  now = Date.now()
): boolean {
  if (!session.lastCastStartedAt) return false;
  return now - session.lastCastStartedAt < CAST_STARTUP_GRACE_MS;
}

export function isSessionPlaybackActive(
  session: TabCastSession,
  now = Date.now()
): boolean {
  const status = session.status;
  if (!status || !status.media?.title) {
    return false;
  }
  const state = (status.transport_state || "").toUpperCase();
  if (ACTIVE_TRANSPORT_STATES.has(state)) {
    return true;
  }
  return isWithinStartupGrace(session, now);
}

/**
 * Activate a cast session for `tabId` on `deviceKey`.
 * - Other tabs casting to DIFFERENT devices stay active (multi-device support).
 * - Other tabs casting to the SAME device are immediately invalidated (single/shared device takeover).
 */
export function activateTabCastSession(
  state: RemoteSessionsState,
  params: {
    tabId: number;
    status: PlaybackStatus;
    deviceKey?: string;
    expand?: boolean;
    now?: number;
  }
): { nextState: RemoteSessionsState; invalidatedTabIds: number[] } {
  const now = params.now ?? Date.now();
  const deviceKey = resolveDeviceKey(params.status.device, params.deviceKey);
  const nextByTab: Record<number, TabCastSession> = {};
  const invalidatedTabIds: number[] = [];

  for (const [rawId, existing] of Object.entries(state.byTab)) {
    const existingTabId = Number(rawId);
    if (existingTabId === params.tabId) {
      continue;
    }
    if (existing.deviceKey === deviceKey) {
      invalidatedTabIds.push(existingTabId);
      continue;
    }
    nextByTab[existingTabId] = existing;
  }

  nextByTab[params.tabId] = {
    tabId: params.tabId,
    deviceKey,
    visible: true,
    expanded: params.expand !== false,
    status: params.status,
    gatewayOnline: true,
    lastCastStartedAt: now,
  };

  return {
    nextState: { byTab: nextByTab },
    invalidatedTabIds,
  };
}

/**
 * Build FloatingRemotePayload strictly scoped to `tabId`.
 * Tabs without their own active cast session ALWAYS receive `visible: false`.
 */
export function buildRemotePayloadForTab(
  state: RemoteSessionsState,
  tabId: number | null,
  now = Date.now()
): FloatingRemotePayload {
  const session = tabId !== null ? state.byTab[tabId] : undefined;
  if (!session || !isSessionPlaybackActive(session, now)) {
    return {
      visible: false,
      expanded: false,
      isOriginTab: false,
      status: null,
      gatewayOnline: session?.gatewayOnline ?? true,
    };
  }

  return {
    visible: Boolean(session.visible),
    expanded: Boolean(session.expanded),
    isOriginTab: true,
    status: session.status,
    gatewayOnline: session.gatewayOnline,
  };
}

export function setTabSessionUi(
  state: RemoteSessionsState,
  tabId: number,
  ui: { visible?: boolean; expanded?: boolean }
): RemoteSessionsState {
  const existing = state.byTab[tabId];
  if (!existing) {
    return state;
  }
  return {
    byTab: {
      ...state.byTab,
      [tabId]: {
        ...existing,
        ...(typeof ui.visible === "boolean" ? { visible: ui.visible } : {}),
        ...(typeof ui.expanded === "boolean" ? { expanded: ui.expanded } : {}),
      },
    },
  };
}

export function removeTabCastSession(
  state: RemoteSessionsState,
  tabId: number
): RemoteSessionsState {
  if (!(tabId in state.byTab)) {
    return state;
  }
  const nextByTab = { ...state.byTab };
  delete nextByTab[tabId];
  return { byTab: nextByTab };
}

export function applyPolledDeviceStatus(
  state: RemoteSessionsState,
  deviceKey: string,
  nextStatus: PlaybackStatus,
  now = Date.now()
): {
  nextState: RemoteSessionsState;
  updatedTabIds: number[];
  endedTabIds: number[];
} {
  const nextByTab: Record<number, TabCastSession> = { ...state.byTab };
  const updatedTabIds: number[] = [];
  const endedTabIds: number[] = [];

  const transportState = (nextStatus.transport_state || "").toUpperCase();
  const playbackStopped =
    !nextStatus.connected ||
    transportState === "STOPPED" ||
    transportState === "NO_MEDIA_PRESENT" ||
    !nextStatus.media?.title;

  for (const [rawId, session] of Object.entries(state.byTab)) {
    const tabId = Number(rawId);
    if (session.deviceKey !== deviceKey) {
      continue;
    }
    if (playbackStopped && !isWithinStartupGrace(session, now)) {
      delete nextByTab[tabId];
      endedTabIds.push(tabId);
      continue;
    }
    nextByTab[tabId] = {
      ...session,
      status: nextStatus,
      gatewayOnline: true,
    };
    updatedTabIds.push(tabId);
  }

  return {
    nextState: { byTab: nextByTab },
    updatedTabIds,
    endedTabIds,
  };
}

export function markDeviceOffline(
  state: RemoteSessionsState,
  deviceKey: string
): { nextState: RemoteSessionsState; affectedTabIds: number[] } {
  const nextByTab: Record<number, TabCastSession> = { ...state.byTab };
  const affectedTabIds: number[] = [];

  for (const [rawId, session] of Object.entries(state.byTab)) {
    const tabId = Number(rawId);
    if (session.deviceKey !== deviceKey) {
      continue;
    }
    nextByTab[tabId] = { ...session, gatewayOnline: false };
    affectedTabIds.push(tabId);
  }

  return { nextState: { byTab: nextByTab }, affectedTabIds };
}

export function hasAnyActiveSessions(
  state: RemoteSessionsState,
  now = Date.now()
): boolean {
  return Object.values(state.byTab).some((s) => isSessionPlaybackActive(s, now));
}

export function listUniqueActiveDeviceKeys(
  state: RemoteSessionsState,
  now = Date.now()
): string[] {
  const keys = new Set<string>();
  for (const session of Object.values(state.byTab)) {
    if (isSessionPlaybackActive(session, now)) {
      keys.add(session.deviceKey);
    }
  }
  return Array.from(keys);
}

export function listActiveSessionSummaries(
  state: RemoteSessionsState,
  now = Date.now()
): TabCastSessionInfo[] {
  return Object.values(state.byTab)
    .filter((session) => isSessionPlaybackActive(session, now))
    .map((session) => ({
      tabId: session.tabId,
      deviceKey: session.deviceKey,
      deviceName: session.status.device?.name || "DLNA 电视",
      visible: session.visible,
      expanded: session.expanded,
      status: session.status,
      gatewayOnline: session.gatewayOnline,
    }));
}
