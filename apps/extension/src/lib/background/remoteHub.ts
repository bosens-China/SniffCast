import type {
  FloatingRemotePayload,
  PlaybackStatus,
  TabCastSessionInfo,
} from "@sniffcast/shared";
import {
  activateTabCastSession,
  applyPolledDeviceStatus,
  buildRemotePayloadForTab,
  createEmptyRemoteSessionsState,
  hasAnyActiveSessions,
  listActiveSessionSummaries,
  listUniqueActiveDeviceKeys,
  markDeviceOffline,
  normalizeRemoteSessionsState,
  removeTabCastSession,
  setTabSessionUi,
  type RemoteSessionsState,
} from "@/lib/remoteSessions";
import { getGatewayClient } from "@/lib/background/castRunner";

const REMOTE_SESSIONS_KEY = "sniffcast_remote_sessions";
const REMOTE_POLL_INTERVAL_MS = 1500;
const MAX_CONSECUTIVE_POLL_FAILURES = 4;

let remotePollTimer: ReturnType<typeof setInterval> | null = null;
let remotePollInFlight = false;
let switchingYouTubeQuality = false;
let qualityRevision = 0;
let consecutivePollFailures = 0;

export function isSwitchingYouTubeQuality(): boolean {
  return switchingYouTubeQuality;
}

export function setSwitchingYouTubeQuality(val: boolean): void {
  switchingYouTubeQuality = val;
}

export function bumpQualityRevision(): void {
  qualityRevision += 1;
}

export async function getActiveTabId(): Promise<number | null> {
  try {
    const [tab] = await chrome.tabs.query({
      active: true,
      currentWindow: true,
    });
    return typeof tab?.id === "number" ? tab.id : null;
  } catch {
    return null;
  }
}

export async function getRemoteSessions(): Promise<RemoteSessionsState> {
  try {
    const res = await chrome.storage.session.get(REMOTE_SESSIONS_KEY);
    return normalizeRemoteSessionsState(res[REMOTE_SESSIONS_KEY]);
  } catch {
    return createEmptyRemoteSessionsState();
  }
}

export async function saveRemoteSessions(
  state: RemoteSessionsState
): Promise<void> {
  try {
    await chrome.storage.session.set({ [REMOTE_SESSIONS_KEY]: state });
  } catch {
    // ignore storage errors
  }
}

export function broadcastCastSessions(state: RemoteSessionsState): void {
  const sessions: TabCastSessionInfo[] = listActiveSessionSummaries(state);
  try {
    void chrome.runtime
      .sendMessage({ type: "CAST_SESSIONS_UPDATED", sessions })
      .catch(() => undefined);
  } catch {
    // ignore when no popup/sidepanel listener is open
  }
}

export async function pushRemoteStateToTab(
  tabId: number,
  state: RemoteSessionsState
): Promise<void> {
  const payload = buildRemotePayloadForTab(state, tabId);
  try {
    await chrome.tabs.sendMessage(tabId, {
      type: "FLOATING_REMOTE_STATE",
      data: payload,
    });
  } catch {
    if (!payload.visible || !chrome.scripting?.executeScript) {
      return;
    }
    try {
      const tab = await chrome.tabs.get(tabId);
      if (!tab.url || !/^https?:\/\//i.test(tab.url)) {
        return;
      }
      await chrome.scripting.executeScript({
        target: { tabId },
        files: ["content-scripts/content.js"],
      });
      await new Promise((r) => setTimeout(r, 150));
      await chrome.tabs.sendMessage(tabId, {
        type: "FLOATING_REMOTE_STATE",
        data: payload,
      });
    } catch {
      // Restricted page or tab closed
    }
  }
}

async function pushRemoteStateToTabs(
  state: RemoteSessionsState,
  tabIds: Iterable<number>
): Promise<void> {
  const unique = Array.from(new Set(tabIds));
  await Promise.all(unique.map((id) => pushRemoteStateToTab(id, state)));
}

export function stopRemotePoller(): void {
  if (remotePollTimer !== null) {
    clearInterval(remotePollTimer);
    remotePollTimer = null;
  }
  consecutivePollFailures = 0;
}

export function ensureRemotePoller(): void {
  if (remotePollTimer !== null) return;
  consecutivePollFailures = 0;
  remotePollTimer = setInterval(() => {
    void pollRemoteStatusTick();
  }, REMOTE_POLL_INTERVAL_MS);
}

async function pollRemoteStatusTick(): Promise<void> {
  if (remotePollInFlight || switchingYouTubeQuality) return;
  const revision = qualityRevision;
  remotePollInFlight = true;
  try {
    let state = await getRemoteSessions();
    const deviceKeys = listUniqueActiveDeviceKeys(state);
    if (deviceKeys.length === 0) {
      stopRemotePoller();
      return;
    }

    const client = await getGatewayClient();
    const tabsToNotify = new Set<number>();
    let anySuccess = false;
    let sessionsChanged = false;

    for (const deviceKey of deviceKeys) {
      try {
        const target = deviceKey === "default" ? undefined : deviceKey;
        const nextStatus = await client.getStatus(target);
        if (revision !== qualityRevision) return;
        anySuccess = true;
        const applied = applyPolledDeviceStatus(state, deviceKey, nextStatus);
        state = applied.nextState;
        applied.updatedTabIds.forEach((id) => tabsToNotify.add(id));
        if (applied.endedTabIds.length > 0) {
          sessionsChanged = true;
          applied.endedTabIds.forEach((id) => tabsToNotify.add(id));
        }
      } catch {
        if (revision !== qualityRevision) return;
        const offline = markDeviceOffline(state, deviceKey);
        state = offline.nextState;
        offline.affectedTabIds.forEach((id) => tabsToNotify.add(id));
      }
    }

    consecutivePollFailures = anySuccess ? 0 : consecutivePollFailures + 1;
    await saveRemoteSessions(state);

    if (
      !hasAnyActiveSessions(state) ||
      consecutivePollFailures >= MAX_CONSECUTIVE_POLL_FAILURES
    ) {
      stopRemotePoller();
    }

    const activeTabId = await getActiveTabId();
    const pushTargets = Array.from(tabsToNotify).filter(
      (id) => id === activeTabId || !(id in state.byTab)
    );
    if (pushTargets.length > 0) {
      await pushRemoteStateToTabs(state, pushTargets);
    }
    if (sessionsChanged) {
      broadcastCastSessions(state);
    }
  } finally {
    remotePollInFlight = false;
  }
}

export async function activateCastSession(
  status: PlaybackStatus,
  originTabId: number | null,
  expand = true,
  deviceTarget?: string
): Promise<FloatingRemotePayload> {
  const resolvedTabId = originTabId ?? (await getActiveTabId());
  const current = await getRemoteSessions();
  if (resolvedTabId === null) {
    return buildRemotePayloadForTab(current, null);
  }

  const { nextState, invalidatedTabIds } = activateTabCastSession(current, {
    tabId: resolvedTabId,
    status,
    deviceKey: deviceTarget,
    expand,
  });

  await saveRemoteSessions(nextState);
  ensureRemotePoller();
  await pushRemoteStateToTabs(nextState, [resolvedTabId, ...invalidatedTabIds]);
  broadcastCastSessions(nextState);

  return buildRemotePayloadForTab(nextState, resolvedTabId);
}

export async function handleShowFloatingRemote(
  targetTabId: number | null,
  expand: boolean
): Promise<FloatingRemotePayload> {
  let state = await getRemoteSessions();
  const resolvedTabId = targetTabId ?? (await getActiveTabId());
  if (resolvedTabId === null) {
    return buildRemotePayloadForTab(state, null);
  }

  const existing = state.byTab[resolvedTabId];
  if (!existing) {
    return buildRemotePayloadForTab(state, resolvedTabId);
  }

  try {
    const client = await getGatewayClient();
    const target = existing.deviceKey === "default" ? undefined : existing.deviceKey;
    const liveStatus = await client.getStatus(target);
    state = applyPolledDeviceStatus(state, existing.deviceKey, liveStatus).nextState;
  } catch {
    state = markDeviceOffline(state, existing.deviceKey).nextState;
  }

  if (state.byTab[resolvedTabId]) {
    state = setTabSessionUi(state, resolvedTabId, { visible: true, expanded: expand });
  }

  await saveRemoteSessions(state);
  if (hasAnyActiveSessions(state)) {
    ensureRemotePoller();
  }
  await pushRemoteStateToTab(resolvedTabId, state);
  broadcastCastSessions(state);
  return buildRemotePayloadForTab(state, resolvedTabId);
}

export async function handleSetFloatingRemoteUi(
  tabId: number | null,
  ui: { visible?: boolean; expanded?: boolean }
): Promise<FloatingRemotePayload> {
  let state = await getRemoteSessions();
  const resolvedTabId = tabId ?? (await getActiveTabId());
  if (resolvedTabId === null) {
    return buildRemotePayloadForTab(state, null);
  }

  state = setTabSessionUi(state, resolvedTabId, ui);
  await saveRemoteSessions(state);

  if (hasAnyActiveSessions(state)) {
    ensureRemotePoller();
  } else {
    stopRemotePoller();
  }
  await pushRemoteStateToTab(resolvedTabId, state);
  broadcastCastSessions(state);
  return buildRemotePayloadForTab(state, resolvedTabId);
}

export async function handleTabRemovedRemote(tabId: number): Promise<void> {
  const current = await getRemoteSessions();
  if (!(tabId in current.byTab)) return;
  const next = removeTabCastSession(current, tabId);
  await saveRemoteSessions(next);
  if (!hasAnyActiveSessions(next)) {
    stopRemotePoller();
  }
  broadcastCastSessions(next);
}

export async function handleTabFocusedRemote(tabId: number): Promise<void> {
  const state = await getRemoteSessions();
  if (hasAnyActiveSessions(state)) {
    ensureRemotePoller();
  }
  await pushRemoteStateToTab(tabId, state);
}
