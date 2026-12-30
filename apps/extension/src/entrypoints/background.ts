import type { ActiveCastJob } from "@sniffcast/shared";
import {
  buildRemotePayloadForTab,
  hasAnyActiveSessions,
  listActiveSessionSummaries,
} from "@/lib/remoteSessions";
import { onMessage } from "@/lib/runtime/messaging";
import { mergeCachedGatewayStatus } from "@/lib/runtime/storage";
import {
  broadcastCastJobUpdate,
  clearCastErrorTimer,
  executeCastJob,
  exportYouTubeCookiesNetscape,
  loadActiveCastJob,
  persistActiveCastJob,
  resolveGatewayUrl,
  scheduleCastErrorCleanup,
} from "@/lib/background/cast/castRunner";
import { registerContextMenu } from "@/lib/background/cast/contextMenu";
import {
  handleRemoteCommand,
  handleSwitchYouTubeQuality,
} from "@/lib/background/cast/remoteCommands";
import {
  activateCastSession,
  ensureRemotePoller,
  getActiveTabId,
  getRemoteSessions,
  handleSetFloatingRemoteUi,
  handleShowFloatingRemote,
  handleTabFocusedRemote,
  handleTabRemovedRemote,
  pushRemoteStateToTab,
} from "@/lib/background/cast/remoteHub";
import {
  cleanupTabTracking,
  collectActiveTabSnapshot,
  didNavigateToDifferentPage,
  refreshTabBadge,
  resetTabMedia,
  tabLastUrl,
} from "@/lib/background/sniff/tabSniffStore";
import { registerWebRequestSniffer } from "@/lib/background/sniff/webRequestSniffer";

function handleTabUrlChange(tabId: number, nextUrl: string): void {
  const prevUrl = tabLastUrl.get(tabId);
  if (nextUrl) tabLastUrl.set(tabId, nextUrl);
  if (nextUrl && didNavigateToDifferentPage(prevUrl, nextUrl)) {
    void resetTabMedia(tabId, nextUrl);
  } else {
    void refreshTabBadge(tabId, nextUrl);
  }
}

async function resolveOriginTabId(
  explicitTabId: number | undefined,
  sender: chrome.runtime.MessageSender
): Promise<number | null> {
  if (typeof explicitTabId === "number") return explicitTabId;
  if (typeof sender.tab?.id === "number") return sender.tab.id;
  return getActiveTabId();
}

export default defineBackground(() => {
  registerWebRequestSniffer();
  registerContextMenu();

  chrome.tabs.onRemoved.addListener((tabId) => {
    cleanupTabTracking(tabId);
    void handleTabRemovedRemote(tabId);
  });

  chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
    if (changeInfo.status === "loading" && changeInfo.url) {
      tabLastUrl.set(tabId, changeInfo.url);
      void resetTabMedia(tabId, changeInfo.url);
      return;
    }
    if (changeInfo.url) {
      handleTabUrlChange(tabId, changeInfo.url);
      return;
    }
    if (changeInfo.status === "complete") {
      if (tab.url) tabLastUrl.set(tabId, tab.url);
      void refreshTabBadge(tabId, tab.url || "");
      void (async () => {
        const state = await getRemoteSessions();
        if (tabId in state.byTab) {
          await pushRemoteStateToTab(tabId, state);
        }
      })();
    }
  });

  chrome.tabs.onActivated.addListener(({ tabId }) => {
    void refreshTabBadge(tabId);
    void handleTabFocusedRemote(tabId);
  });

  onMessage("PAGE_URL_CHANGED", ({ data, sender }) => {
    if (sender.tab?.id == null) return;
    handleTabUrlChange(sender.tab.id, data.url || sender.tab.url || "");
  });

  onMessage("START_CAST", async ({ data, sender }) => {
    const deviceTarget = data.deviceTarget?.trim() || undefined;
    const originTabId = await resolveOriginTabId(data.tabId, sender);
    const existing = await loadActiveCastJob();
    if (
      existing &&
      existing.status === "casting" &&
      existing.targetKey === data.targetKey &&
      existing.tabId === (originTabId ?? undefined)
    ) {
      return { ok: true, job: existing, deduped: true };
    }

    clearCastErrorTimer();
    const job: ActiveCastJob = {
      id: `cast_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
      kind: data.kind,
      targetKey: data.targetKey,
      title: data.title || "投屏任务",
      startedAt: Date.now(),
      stage: "正在解析并推送到电视...",
      status: "casting",
      error: null,
      tabId: originTabId ?? undefined,
      deviceKey: deviceTarget,
    };

    await persistActiveCastJob(job);
    broadcastCastJobUpdate({ job });

    const gatewayUrl = await resolveGatewayUrl(data.gatewayUrl);
    try {
      const status = await executeCastJob(
        data.kind,
        data.payload || {},
        gatewayUrl,
        Number.isSafeInteger(data.startedAt) ? data.startedAt : job.startedAt,
        deviceTarget
      );
      await activateCastSession(status, originTabId, true, deviceTarget);
      await mergeCachedGatewayStatus(status);
      const currentJob = await loadActiveCastJob();
      const isCurrentJob = currentJob?.id === job.id;
      if (isCurrentJob) {
        await persistActiveCastJob(null);
      }
      broadcastCastJobUpdate({
        job: isCurrentJob ? null : currentJob,
        status,
        completedTitle: job.title,
        tabId: originTabId ?? undefined,
      });
      return { ok: true, status };
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : "投屏失败";
      const failedJob: ActiveCastJob = { ...job, status: "error", error: errMsg };
      const currentJob = await loadActiveCastJob();
      if (currentJob?.id === job.id) {
        await persistActiveCastJob(failedJob);
        scheduleCastErrorCleanup(failedJob.id);
      }
      broadcastCastJobUpdate({
        job: failedJob,
        tabId: originTabId ?? undefined,
      });
      return { ok: false, error: errMsg, job: failedJob };
    }
  });

  onMessage("GET_ACTIVE_CAST_JOB", () => loadActiveCastJob());

  onMessage("CLEAR_CAST_JOB", async () => {
    clearCastErrorTimer();
    await persistActiveCastJob(null);
    broadcastCastJobUpdate({ job: null });
  });

  onMessage("GET_TAB_CAST_SESSIONS", async () =>
    listActiveSessionSummaries(await getRemoteSessions())
  );

  onMessage("SHOW_FLOATING_REMOTE", async ({ data, sender }) => {
    const targetTabId = await resolveOriginTabId(data.tabId, sender);
    return handleShowFloatingRemote(targetTabId, data.expand !== false);
  });

  onMessage("GET_FLOATING_REMOTE_STATE", async ({ sender }) => {
    const state = await getRemoteSessions();
    const tabId = typeof sender.tab?.id === "number" ? sender.tab.id : null;
    if (hasAnyActiveSessions(state)) ensureRemotePoller();
    return buildRemotePayloadForTab(state, tabId);
  });

  onMessage("SET_FLOATING_REMOTE_UI", async ({ data, sender }) => {
    const tabId =
      typeof sender.tab?.id === "number" ? sender.tab.id : await getActiveTabId();
    return handleSetFloatingRemoteUi(tabId, data);
  });

  onMessage("SWITCH_YOUTUBE_QUALITY", ({ data, sender }) =>
    handleSwitchYouTubeQuality(
      typeof sender.tab?.id === "number" ? sender.tab.id : null,
      Number(data.height),
      String(data.sessionId || "")
    )
  );

  onMessage("REMOTE_COMMAND", ({ data, sender }) =>
    handleRemoteCommand(
      typeof sender.tab?.id === "number" ? sender.tab.id : null,
      data.command,
      data.value
    )
  );

  onMessage("GET_YOUTUBE_COOKIES", async ({ sender }) => {
    if (sender.tab) return null;
    return (await exportYouTubeCookiesNetscape()) ?? null;
  });

  onMessage("GET_ACTIVE_TAB_SNAPSHOT", () => collectActiveTabSnapshot());

  onMessage("CLEAR_TAB_SNIFF", async ({ data }) => {
    await resetTabMedia(data.tabId);
  });

  onMessage("CAST_MAGNET_FROM_PAGE", async ({ data, sender }) => {
    try {
      const gatewayUrl = await resolveGatewayUrl();
      const status = await executeCastJob(
        "magnet",
        {
          magnet_uri: String(data.magnetUri || ""),
          title: String(data.title || ""),
          subtitle_mode: "auto",
        },
        gatewayUrl,
        Date.now()
      );
      const originTabId = typeof sender.tab?.id === "number" ? sender.tab.id : null;
      await activateCastSession(status, originTabId, true);
      return { ok: true };
    } catch (err) {
      return {
        ok: false,
        error: err instanceof Error ? err.message : "Cast failed",
      };
    }
  });
});
