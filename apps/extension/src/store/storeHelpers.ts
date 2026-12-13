import {
  GatewayClient,
  type ActiveCastJob,
  type DlnaDevice,
  type PlaybackStatus,
  type TabCastSessionInfo,
} from "@sniffcast/shared";
import { resolveDeviceKey } from "@/lib/remoteSessions";
import { saveCachedGatewayState } from "@/lib/runtime/storage";
import type { AppState, MainTab } from "./storeTypes";

export const gatewayClient = new GatewayClient();

let lastCastNoticeKey = "";
let lastCastNoticeAt = 0;

export function normalizeMainTab(tab: unknown): MainTab {
  return tab === "magnet" ? "magnet" : "sniff";
}

export function shouldEmitCastNotice(key: string): boolean {
  const now = Date.now();
  if (key === lastCastNoticeKey && now - lastCastNoticeAt < 2500) {
    return false;
  }
  lastCastNoticeKey = key;
  lastCastNoticeAt = now;
  return true;
}

export function persistGatewayCacheFromState(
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
): void {
  void saveCachedGatewayState({
    gatewayOnline: overrides?.gatewayOnline ?? state.gatewayOnline,
    devices: overrides?.devices ?? state.devices,
    selectedDevice:
      overrides && "selectedDevice" in overrides
        ? (overrides.selectedDevice ?? null)
        : state.selectedDevice,
    status:
      overrides && "status" in overrides ? (overrides.status ?? null) : state.status,
    activeTab: overrides?.activeTab ?? state.activeTab,
  });
}

export function isCastJobBlockingTab(
  activeCastJob: ActiveCastJob | null,
  tabId: number | undefined,
  deviceLocation: string | undefined
): boolean {
  return (
    activeCastJob?.status === "casting" &&
    (activeCastJob.tabId === undefined ||
      activeCastJob.tabId === tabId ||
      (Boolean(deviceLocation) && activeCastJob.deviceKey === deviceLocation))
  );
}

export function findCurrentTabSession(
  sessions: TabCastSessionInfo[],
  tabId: number | undefined
): TabCastSessionInfo | null {
  if (typeof tabId !== "number") {
    return null;
  }
  return sessions.find((s) => s.tabId === tabId) ?? null;
}

/**
 * Resolve the effective target device for `tabId`:
 * 1. If this tab has an active cast session -> that session's device
 * 2. Else if user explicitly selected a device on this tab -> that device
 * 3. Else if multiple devices exist and the default device is occupied by another tab -> pick an idle device
 * 4. Else fall back to `fallbackSelected` or `devices[0]`
 */
export function resolveTargetDeviceForTab(params: {
  tabId: number | undefined;
  devices: DlnaDevice[];
  fallbackSelected: DlnaDevice | null;
  tabDeviceSelections: Record<number, string>;
  tabCastSessions: TabCastSessionInfo[];
}): DlnaDevice | null {
  const {
    tabId,
    devices,
    fallbackSelected,
    tabDeviceSelections,
    tabCastSessions,
  } = params;

  const findByTarget = (target: string | undefined): DlnaDevice | null => {
    if (!target) return null;
    return devices.find((d) => d.location === target || d.udn === target) ?? null;
  };

  if (typeof tabId === "number") {
    const active = findCurrentTabSession(tabCastSessions, tabId);
    if (active) {
      return findByTarget(active.deviceKey) ?? active.status.device ?? fallbackSelected;
    }

    const explicit = findByTarget(tabDeviceSelections[tabId]);
    if (explicit) {
      return explicit;
    }

    if (devices.length > 1) {
      const occupiedKeys = new Set(
        tabCastSessions
          .filter((s) => s.tabId !== tabId)
          .map((s) => s.deviceKey)
      );
      const fallbackKey = fallbackSelected
        ? resolveDeviceKey(fallbackSelected)
        : "";
      if (fallbackKey && occupiedKeys.has(fallbackKey)) {
        const idle = devices.find((d) => !occupiedKeys.has(resolveDeviceKey(d)));
        if (idle) {
          return idle;
        }
      }
    }
  }

  return fallbackSelected ?? devices[0] ?? null;
}

export function upsertMockTabSession(
  sessions: TabCastSessionInfo[],
  tabId: number,
  device: DlnaDevice,
  status: PlaybackStatus
): TabCastSessionInfo[] {
  const deviceKey = resolveDeviceKey(device);
  const kept = sessions.filter(
    (s) => s.tabId !== tabId && s.deviceKey !== deviceKey
  );
  return [
    ...kept,
    {
      tabId,
      deviceKey,
      deviceName: device.name,
      visible: true,
      expanded: true,
      status,
      gatewayOnline: true,
    },
  ];
}
