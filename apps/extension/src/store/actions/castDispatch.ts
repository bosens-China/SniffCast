import {
  isLoopbackGatewayUrl,
  type ActiveCastJob,
  type CastJobKind,
  type PlaybackStatus,
} from "@sniffcast/shared";
import {
  fetchYouTubeCookies,
  hasExtensionRuntime,
  notifyCastStarted,
  startCast,
} from "@/lib/runtime/bridge";
import {
  gatewayClient,
  persistGatewayCacheFromState,
  shouldEmitCastNotice,
  upsertMockTabSession,
} from "../storeHelpers";
import type { StoreGet, StoreSet } from "../storeTypes";

export interface DispatchCastParams {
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

/**
 * Unified cast dispatcher for popup & sidepanel actions:
 * - Inside the Chrome extension runtime, hands the job to the background service worker
 *   (`START_CAST`) so it survives popup closure and keeps per-tab floating remotes in sync.
 * - Outside the extension runtime (standalone Vite preview), calls `gatewayClient.castJob` directly.
 */
export async function dispatchCast(
  set: StoreSet,
  get: StoreGet,
  params: DispatchCastParams
): Promise<void> {
  const tabId = get().tabSnapshot?.tabId;
  const deviceTarget = get().selectedDevice?.location;
  const startedAt = Date.now();
  const inExtension = hasExtensionRuntime();

  const optimisticJob: ActiveCastJob | null = inExtension
    ? {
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
      }
    : null;

  set({
    busyAction: params.busyKey,
    ...(optimisticJob ? { activeCastJob: optimisticJob } : {}),
    ...(params.loadingToast === null ? { toast: null } : {}),
    ...(params.closeSettings ? { settingsOpen: false } : {}),
  });
  if (params.loadingToast) {
    get().showToast(params.loadingToast, "loading");
  }

  try {
    if (inExtension) {
      const resp = await startCast({
        kind: params.kind,
        startedAt,
        targetKey: params.targetKey,
        title: params.title,
        payload: params.payload,
        tabId,
        deviceTarget,
        gatewayUrl: get().gatewayUrl,
      });

      if (resp?.deduped && resp.job) {
        set({ activeCastJob: resp.job });
        return;
      }
      if (resp?.ok && resp.status) {
        const selectedDevice = resp.status.device ?? get().selectedDevice;
        set({ status: resp.status, selectedDevice, activeCastJob: null });
        persistGatewayCacheFromState(get(), {
          selectedDevice,
          status: resp.status,
        });
        await get().syncTabCastSessions();
        if (
          shouldEmitCastNotice(`ok:${params.title}:${resp.status.media?.url || ""}`)
        ) {
          get().showToast(params.successMessage, "success");
        }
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
      return;
    }

    const payload =
      params.kind === "youtube" && isLoopbackGatewayUrl(get().gatewayUrl)
        ? { ...params.payload, cookies_txt: await fetchYouTubeCookies() }
        : params.payload;
    const status = await gatewayClient.castJob(params.kind, payload, deviceTarget);
    set({ status });
    get().showToast(params.successMessage, "success");
    await notifyCastStarted(status, tabId, deviceTarget);
  } catch (err) {
    if (inExtension) set({ activeCastJob: null });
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
  void notifyCastStarted(withDevice, tabId, device?.location);
}
