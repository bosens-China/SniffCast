import {
  GatewayClient,
  type ActiveCastJob,
} from "@sniffcast/shared";
import { saveCachedGatewayState } from "@/lib/runtime/storage";
import type { AppState, MainTab } from "./storeTypes";

export {
  findCurrentTabSession,
  resolveTargetDeviceForTab,
} from "./deviceGate";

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
