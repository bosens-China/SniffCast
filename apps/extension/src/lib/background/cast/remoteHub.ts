import type { FloatingRemotePayload, PlaybackStatus } from "@sniffcast/shared";
import {
  activateTabCastSession,
  applyPolledDeviceStatus,
  buildRemotePayloadForTab,
  deviceKeyToTarget,
  hasAnyActiveSessions,
  listActiveSessionSummaries,
  listUniqueActiveDeviceKeys,
  markDeviceOffline,
  removeTabCastSession,
  setTabSessionUi,
  type RemoteSessionsState,
} from "@/lib/remoteSessions";
import { fireAndForget, sendMessage } from "@/lib/runtime/messaging";
import { loadRemoteSessions, saveRemoteSessions } from "@/lib/runtime/storage";
import { getGatewayClient } from "./castRunner";

export { saveRemoteSessions };

const REMOTE_POLL_INTERVAL_MS = 1500;
const MAX_CONSECUTIVE_POLL_FAILURES = 4;

let remotePollTimer: ReturnType<typeof setInterval> | null = null;
let remotePollInFlight = false;
let switchingYouTubeQuality = false;
let sessionRevision = 0;
let consecutivePollFailures = 0;

export function isSwitchingYouTubeQuality(): boolean {
  return switchingYouTubeQuality;
}

export function setSwitchingYouTubeQuality(val: boolean): void {
  switchingYouTubeQuality = val;
}

export function bumpSessionRevision(): void {
  sessionRevision += 1;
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

export function getRemoteSessions(): Promise<RemoteSessionsState> {
  return loadRemoteSessions();
}

export function broadcastCastSessions(state: RemoteSessionsState): void {
  const sessions = listActiveSessionSummaries(state);
  fireAndForget(() => sendMessage("CAST_SESSIONS_UPDATED", sessions));
}

export async function pushRemoteStateToTab(
  tabId: number,
  state: RemoteSessionsState
): Promise<void> {
  const payload = buildRemotePayloadForTab(state, tabId);
  try {
    await sendMessage("FLOATING_REMOTE_STATE", payload, tabId);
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
      await sendMessage("FLOATING_REMOTE_STATE", payload, tabId);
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
  const revision = sessionRevision;
  remotePollInFlight = true;
  try {
    const initialState = await getRemoteSessions();
    const deviceKeys = listUniqueActiveDeviceKeys(initialState);
    if (deviceKeys.length === 0) {
      stopRemotePoller();
      return;
    }

    const client = await getGatewayClient();
    const pollResults: Array<
      | { deviceKey: string; ok: true; status: PlaybackStatus }
      | { deviceKey: string; ok: false }
    > = [];

    for (const deviceKey of deviceKeys) {
      try {
        const nextStatus = await client.getStatus(deviceKeyToTarget(deviceKey));
        if (revision !== sessionRevision) return;
        pollResults.push({ deviceKey, ok: true, status: nextStatus });
      } catch {
        if (revision !== sessionRevision) return;
        pollResults.push({ deviceKey, ok: false });
      }
    }

    if (revision !== sessionRevision) return;
    let state = await getRemoteSessions();
    if (revision !== sessionRevision) return;

    const tabsToNotify = new Set<number>();
    let anySuccess = false;
    let sessionsChanged = false;

    for (const result of pollResults) {
      if (result.ok) {
        anySuccess = true;
        const applied = applyPolledDeviceStatus(state, result.deviceKey, result.status);
        state = applied.nextState;
        applied.updatedTabIds.forEach((id) => tabsToNotify.add(id));
        if (applied.endedTabIds.length > 0) {
          sessionsChanged = true;
          applied.endedTabIds.forEach((id) => tabsToNotify.add(id));
        }
      } else {
        const offline = markDeviceOffline(state, result.deviceKey);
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
  bumpSessionRevision();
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

  bumpSessionRevision();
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
  bumpSessionRevision();
  let state = await getRemoteSessions();
  const resolvedTabId = targetTabId ?? (await getActiveTabId());
  if (resolvedTabId === null) {
    return buildRemotePayloadForTab(state, null);
  }

  const existing = state.byTab[resolvedTabId];
  if (!existing) {
    return buildRemotePayloadForTab(state, resolvedTabId);
  }

  let liveStatus: PlaybackStatus | null = null;
  try {
    const client = await getGatewayClient();
    liveStatus = await client.getStatus(deviceKeyToTarget(existing.deviceKey));
  } catch {
    // mark offline below
  }

  state = await getRemoteSessions();
  if (state.byTab[resolvedTabId]) {
    state = liveStatus
      ? applyPolledDeviceStatus(state, existing.deviceKey, liveStatus).nextState
      : markDeviceOffline(state, existing.deviceKey).nextState;
  }

  if (state.byTab[resolvedTabId]) {
    state = setTabSessionUi(state, resolvedTabId, { visible: true, expanded: expand });
  }

  bumpSessionRevision();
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
  bumpSessionRevision();
  let state = await getRemoteSessions();
  const resolvedTabId = tabId ?? (await getActiveTabId());
  if (resolvedTabId === null) {
    return buildRemotePayloadForTab(state, null);
  }

  state = setTabSessionUi(state, resolvedTabId, ui);
  bumpSessionRevision();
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
  bumpSessionRevision();
  const current = await getRemoteSessions();
  if (!(tabId in current.byTab)) return;
  const next = removeTabCastSession(current, tabId);
  bumpSessionRevision();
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
