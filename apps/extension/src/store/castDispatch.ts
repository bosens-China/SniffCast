import type { ActiveCastJob, CastJobKind, PlaybackStatus } from "@sniffcast/shared";
import { saveCachedGatewayState } from "@/lib/bridge";
import {
  notifyCastStarted,
  shouldEmitCastNotice,
  upsertMockTabSession,
} from "./storeHelpers";
import type { StartCastResponse, StoreGet, StoreSet } from "./storeTypes";

export interface DispatchExtensionCastParams {
  kind: CastJobKind;
  targetKey: string;
  busyKey: string;
  title: string;
  stage: string;
  payload: Record<string, unknown>;
  successMessage: string;
  fallbackError: string;
  loadingToast?: string | null;
  closeSettings?: boolean;
}

export async function dispatchExtensionCast(
  set: StoreSet,
  get: StoreGet,
  params: DispatchExtensionCastParams
): Promise<void> {
  const tabId = get().tabSnapshot?.tabId;
  const deviceTarget = get().selectedDevice?.location;
  const startedAt = Date.now();
  const optimisticJob: ActiveCastJob = {
    id: `pending_${params.kind}_${params.targetKey}`,
    kind: params.kind,
    targetKey: params.targetKey,
    title: params.title,
    startedAt,
    stage: params.stage,
    status: "casting",
    error: null,
    tabId,
    deviceKey: deviceTarget,
  };

  set({
    busyAction: params.busyKey,
    activeCastJob: optimisticJob,
    ...(params.loadingToast === null ? { toast: null } : {}),
    ...(params.closeSettings ? { settingsOpen: false } : {}),
  });
  if (params.loadingToast) {
    get().showToast(params.loadingToast, "loading");
  }

  try {
    const resp = (await chrome.runtime.sendMessage({
      type: "START_CAST",
      kind: params.kind,
      startedAt,
      targetKey: params.targetKey,
      title: params.title,
      payload: params.payload,
      tabId,
      deviceTarget,
      gatewayUrl: get().gatewayUrl,
    })) as StartCastResponse | undefined;

    if (resp?.deduped && resp.job) {
      set({ activeCastJob: resp.job });
      return;
    }
    if (resp?.ok && resp.status) {
      const selectedDevice = resp.status.device ?? get().selectedDevice;
      set({ status: resp.status, selectedDevice, activeCastJob: null });
      void saveCachedGatewayState({
        gatewayOnline: get().gatewayOnline,
        devices: get().devices,
        selectedDevice,
        status: resp.status,
        activeTab: get().activeTab,
      });
      await get().syncTabCastSessions();
      if (
        shouldEmitCastNotice(
          `ok:${params.title}:${resp.status.media?.url || ""}`
        )
      ) {
        get().showToast(params.successMessage, "success");
      }
      get().onCastSuccess?.();
    } else {
      set({ activeCastJob: null });
      const errId = resp?.job?.id || params.targetKey;
      if (shouldEmitCastNotice(`err:${errId}`)) {
        get().showToast(
          `投屏失败：${resp?.error || params.fallbackError}`,
          "error"
        );
      }
    }
  } catch (err) {
    set({ activeCastJob: null });
    get().showToast(
      `投屏失败：${err instanceof Error ? err.message : params.fallbackError}`,
      "error"
    );
  } finally {
    set({ busyAction: null });
  }
}

export function applyMockCast(
  set: StoreSet,
  get: StoreGet,
  nextStatus: PlaybackStatus,
  toastText: string
): void {
  const device = get().selectedDevice;
  const tabId = get().tabSnapshot?.tabId ?? 1;
  const withDevice: PlaybackStatus = {
    ...nextStatus,
    device: device ?? nextStatus.device,
  };
  const nextSessions = device
    ? upsertMockTabSession(get().tabCastSessions, tabId, device, withDevice)
    : get().tabCastSessions;
  set({ status: withDevice, tabCastSessions: nextSessions });
  get().showToast(toastText, "success");
  void notifyCastStarted(
    withDevice,
    get().onCastSuccess,
    tabId,
    device?.location
  );
}
