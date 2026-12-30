import type { DlnaDevice, TabCastSessionInfo } from "@sniffcast/shared";
import {
  resolveScanOutcome,
  type PendingCastState,
  type ScanGateOutcome,
} from "@sniffcast/shared/helpers/devices";
import { resolveDeviceKey } from "../lib/remoteSessions.ts";
import type { StoreGet, StoreSet } from "./storeTypes.ts";

export type ExtensionScanOutcome = ScanGateOutcome;

export function resolveExtensionScanOutcome(
  devices: DlnaDevice[],
  selectedDevice: DlnaDevice | null
): ExtensionScanOutcome {
  return resolveScanOutcome({ devices, selected: selectedDevice });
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
 * 4. Else fall back to `fallbackSelected` (never blind-pick `devices[0]` across unfamiliar TVs)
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

  return fallbackSelected ?? null;
}

let pendingSeq = 0;
let pendingExecute: (() => Promise<void>) | null = null;

export function cancelExtensionPendingCast(set: StoreSet): void {
  pendingSeq += 1;
  pendingExecute = null;
  set({ pendingCast: null });
}

export async function consumeExtensionPendingCast(
  set: StoreSet,
  get: StoreGet,
  options?: { onlyWhenSelecting?: boolean }
): Promise<boolean> {
  if (options?.onlyWhenSelecting && get().pendingCast?.phase !== "selecting") {
    return false;
  }
  const run = pendingExecute;
  if (!run || !get().selectedDevice) return false;
  pendingSeq += 1;
  pendingExecute = null;
  set({ pendingCast: null });
  await run();
  return true;
}

export async function ensureDeviceForCast(
  set: StoreSet,
  get: StoreGet,
  label: string,
  execute: () => Promise<void>
): Promise<void> {
  if (get().selectedDevice) {
    await execute();
    return;
  }
  if (!get().gatewayOnline) {
    get().showToast("本地网关未连接，请先启动网关", "error");
    return;
  }

  const seq = ++pendingSeq;
  const cleanLabel = label.trim() || "当前视频";
  const nextPending: PendingCastState = { label: cleanLabel, phase: "scanning" };
  pendingExecute = execute;
  set({ pendingCast: nextPending, settingsOpen: false });

  await get().scanDevices({ silent: true });
  if (pendingSeq !== seq) return;

  const outcome = resolveExtensionScanOutcome(get().devices, get().selectedDevice);
  if (outcome.action === "cast") {
    if (outcome.needsSelect) {
      await get().selectDevice(outcome.device.location);
      if (pendingSeq !== seq) return;
      if (!get().selectedDevice) {
        set({ pendingCast: { label: cleanLabel, phase: "selecting" } });
        return;
      }
    }
    const run = pendingExecute;
    pendingSeq += 1;
    pendingExecute = null;
    set({ pendingCast: null });
    if (run) await run();
    return;
  }

  set({ pendingCast: { label: cleanLabel, phase: "selecting" } });
  get().showToast(
    outcome.reason === "multiple"
      ? "发现多台电视，请在顶部选择一台后自动投屏"
      : "未搜到电视，开机后点击扫描或添加 IP 将自动投屏",
    outcome.reason === "empty" ? "error" : "info"
  );
}
