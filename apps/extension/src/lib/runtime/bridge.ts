import type {
  ActiveCastJob,
  PlaybackStatus,
  TabCastSessionInfo,
  TabSniffSnapshot,
} from "@sniffcast/shared";
import {
  sendMessage,
  sendWithTimeout,
  type StartCastRequest,
  type StartCastResponse,
} from "./messaging";
import { SNIFF_TAB_PREFIX } from "./storage";

/** Popup / sidepanel helpers that talk to the background service worker. */

export function hasExtensionRuntime(): boolean {
  return typeof chrome !== "undefined" && Boolean(chrome.runtime?.id);
}

async function request<T>(send: () => Promise<T>, fallback: T): Promise<T> {
  if (!hasExtensionRuntime()) return fallback;
  try {
    return await send();
  } catch {
    return fallback;
  }
}

export function fetchActiveTabSnapshot(): Promise<TabSniffSnapshot | null> {
  return request(() => sendMessage("GET_ACTIVE_TAB_SNAPSHOT"), null);
}

export async function fetchTabCastSessions(): Promise<TabCastSessionInfo[]> {
  const sessions = await request(() => sendMessage("GET_TAB_CAST_SESSIONS"), []);
  return Array.isArray(sessions) ? sessions : [];
}

export function fetchActiveCastJob(): Promise<ActiveCastJob | null> {
  return request(() => sendMessage("GET_ACTIVE_CAST_JOB"), null);
}

export async function clearTabSniffPool(tabId: number): Promise<void> {
  await request(() => sendMessage("CLEAR_TAB_SNIFF", { tabId }), undefined);
}

export async function fetchYouTubeCookies(): Promise<string | undefined> {
  const cookies = await request(() => sendMessage("GET_YOUTUBE_COOKIES"), null);
  return cookies?.trim() ? cookies : undefined;
}

export function startCast(req: StartCastRequest): Promise<StartCastResponse | undefined> {
  return sendMessage("START_CAST", req);
}

export async function clearCastJob(): Promise<void> {
  if (!hasExtensionRuntime()) return;
  await sendWithTimeout(() => sendMessage("CLEAR_CAST_JOB"), 800);
}

export async function notifyCastStarted(
  status: PlaybackStatus,
  tabId?: number,
  deviceTarget?: string
): Promise<void> {
  if (!hasExtensionRuntime()) return;
  await sendWithTimeout(() =>
    sendMessage("CAST_STARTED", { status, tabId, deviceTarget, expand: true })
  );
}

export async function showFloatingRemote(tabId?: number): Promise<void> {
  if (!hasExtensionRuntime()) return;
  await sendWithTimeout(() => sendMessage("SHOW_FLOATING_REMOTE", { tabId, expand: true }));
}

/** Debounce-friendly hook: invoke `onChange` when the given tab's sniff pool changes. */
export function subscribeSniffUpdates(
  getTabId: () => number | undefined,
  onChange: () => void
): () => void {
  if (typeof chrome === "undefined" || !chrome.storage?.session?.onChanged) {
    return () => undefined;
  }
  const listener = (changes: Record<string, chrome.storage.StorageChange>) => {
    const tabId = getTabId();
    const touched = Object.keys(changes).some(
      (key) =>
        key.startsWith(SNIFF_TAB_PREFIX) &&
        (tabId == null || key === `${SNIFF_TAB_PREFIX}${tabId}`)
    );
    if (touched) onChange();
  };
  chrome.storage.session.onChanged.addListener(listener);
  return () => chrome.storage.session.onChanged.removeListener(listener);
}

export async function openSidePanelFromPopup(): Promise<boolean> {
  try {
    if (typeof chrome !== "undefined" && chrome.sidePanel?.open && chrome.tabs?.query) {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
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
