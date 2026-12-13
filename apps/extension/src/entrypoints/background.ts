import type {
  ActiveCastJob,
  CastJobKind,
  PlaybackStatus,
  RemoteCommandType,
} from "@sniffcast/shared";
import {
  buildRemotePayloadForTab,
  hasAnyActiveSessions,
  listActiveSessionSummaries,
} from "@/lib/remoteSessions";
import {
  broadcastCastJobUpdate,
  clearCastErrorTimer,
  executeCastJob,
  exportYouTubeCookiesNetscape,
  getConfiguredGatewayUrl,
  getGatewayClient,
  loadActiveCastJob,
  persistActiveCastJob,
  scheduleCastErrorCleanup,
  updateCachedGatewayStatus,
} from "@/lib/background/castRunner";
import { registerContextMenu } from "@/lib/background/contextMenu";
import {
  handleRemoteCommand,
  handleSwitchYouTubeQuality,
} from "@/lib/background/remoteCommands";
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
} from "@/lib/background/remoteHub";
import {
  cleanupTabTracking,
  collectActiveTabSnapshot,
  didNavigateToDifferentPage,
  enqueueTabMutation,
  refreshTabBadge,
  saveTabMedia,
  tabLastUrl,
} from "@/lib/background/tabSniffStore";
import { registerWebRequestSniffer } from "@/lib/background/webRequestSniffer";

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
      void enqueueTabMutation(tabId, async () => {
        await saveTabMedia(tabId, [], changeInfo.url);
      });
      return;
    }

    if (changeInfo.url) {
      const prevUrl = tabLastUrl.get(tabId);
      tabLastUrl.set(tabId, changeInfo.url);
      if (didNavigateToDifferentPage(prevUrl, changeInfo.url)) {
        void enqueueTabMutation(tabId, async () => {
          await saveTabMedia(tabId, [], changeInfo.url);
        });
      } else {
        void refreshTabBadge(tabId, changeInfo.url);
      }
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

  chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (message?.type === "PAGE_URL_CHANGED" && sender.tab?.id != null) {
      const tabId = sender.tab.id;
      const nextUrl =
        typeof message.url === "string" ? message.url : sender.tab.url || "";
      const prevUrl = tabLastUrl.get(tabId);
      if (nextUrl) tabLastUrl.set(tabId, nextUrl);
      if (nextUrl && didNavigateToDifferentPage(prevUrl, nextUrl)) {
        void enqueueTabMutation(tabId, async () => {
          await saveTabMedia(tabId, [], nextUrl);
        });
      } else {
        void refreshTabBadge(tabId, nextUrl);
      }
      sendResponse({ ok: true });
      return false;
    }

    if (message?.type === "START_CAST") {
      void (async () => {
        const kind = message.kind as CastJobKind;
        const targetKey = String(message.targetKey || "");
        const title = String(message.title || "投屏任务");
        const deviceTarget =
          typeof message.deviceTarget === "string" && message.deviceTarget.trim()
            ? message.deviceTarget.trim()
            : undefined;
        const payload =
          message.payload && typeof message.payload === "object"
            ? (message.payload as Record<string, unknown>)
            : {};
        const originTabId =
          typeof message.tabId === "number"
            ? message.tabId
            : typeof sender.tab?.id === "number"
              ? sender.tab.id
              : await getActiveTabId();

        const existing = await loadActiveCastJob();
        if (
          existing &&
          existing.status === "casting" &&
          existing.targetKey === targetKey &&
          existing.tabId === (originTabId ?? undefined)
        ) {
          sendResponse({ ok: true, job: existing, deduped: true });
          return;
        }

        clearCastErrorTimer();
        const job: ActiveCastJob = {
          id: `cast_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
          kind,
          targetKey,
          title,
          startedAt: Date.now(),
          stage: "正在解析并推送到电视...",
          status: "casting",
          error: null,
          tabId: originTabId ?? undefined,
          deviceKey: deviceTarget,
        };

        await persistActiveCastJob(job);
        broadcastCastJobUpdate({ job });

        const resolvedGatewayUrl =
          typeof message.gatewayUrl === "string" && message.gatewayUrl.trim()
            ? message.gatewayUrl.trim().replace(/\/+$/, "")
            : await getConfiguredGatewayUrl();

        try {
          const status = await executeCastJob(
            kind,
            payload,
            resolvedGatewayUrl,
            Number.isSafeInteger(message.startedAt)
              ? message.startedAt
              : job.startedAt,
            deviceTarget
          );
          await activateCastSession(status, originTabId, true, deviceTarget);
          await updateCachedGatewayStatus(status);
          await persistActiveCastJob(null);
          broadcastCastJobUpdate({
            job: null,
            status,
            completedTitle: title,
            tabId: originTabId ?? undefined,
          });
          sendResponse({ ok: true, status });
        } catch (err) {
          const errMsg = err instanceof Error ? err.message : "投屏失败";
          const failedJob: ActiveCastJob = { ...job, status: "error", error: errMsg };
          await persistActiveCastJob(failedJob);
          broadcastCastJobUpdate({ job: failedJob });
          scheduleCastErrorCleanup(failedJob.id);
          sendResponse({ ok: false, error: errMsg, job: failedJob });
        }
      })();
      return true;
    }

    if (message?.type === "GET_ACTIVE_CAST_JOB") {
      void loadActiveCastJob().then((job) => sendResponse({ ok: true, job }));
      return true;
    }

    if (message?.type === "CLEAR_CAST_JOB") {
      clearCastErrorTimer();
      void persistActiveCastJob(null).then(() => {
        broadcastCastJobUpdate({ job: null });
        sendResponse({ ok: true });
      });
      return true;
    }

    if (message?.type === "GET_TAB_CAST_SESSIONS") {
      void getRemoteSessions().then((state) => {
        sendResponse({ ok: true, sessions: listActiveSessionSummaries(state) });
      });
      return true;
    }

    if (message?.type === "CAST_STARTED") {
      void (async () => {
        const status = (message.status ?? null) as PlaybackStatus | null;
        if (!status) {
          sendResponse({ ok: false, error: "Missing playback status" });
          return;
        }
        const originTabId =
          typeof message.tabId === "number"
            ? message.tabId
            : typeof sender.tab?.id === "number"
              ? sender.tab.id
              : await getActiveTabId();
        const deviceTarget =
          typeof message.deviceTarget === "string" ? message.deviceTarget : undefined;
        const data = await activateCastSession(
          status,
          originTabId,
          message.expand !== false,
          deviceTarget
        );
        sendResponse({ ok: true, data });
      })();
      return true;
    }

    if (message?.type === "SHOW_FLOATING_REMOTE") {
      void (async () => {
        const targetTabId =
          typeof message.tabId === "number"
            ? message.tabId
            : typeof sender.tab?.id === "number"
              ? sender.tab.id
              : await getActiveTabId();
        const data = await handleShowFloatingRemote(
          targetTabId,
          message.expand !== false
        );
        sendResponse({ ok: true, data });
      })();
      return true;
    }

    if (message?.type === "GET_FLOATING_REMOTE_STATE") {
      void (async () => {
        const state = await getRemoteSessions();
        const tabId = typeof sender.tab?.id === "number" ? sender.tab.id : null;
        if (hasAnyActiveSessions(state)) ensureRemotePoller();
        sendResponse({ ok: true, data: buildRemotePayloadForTab(state, tabId) });
      })();
      return true;
    }

    if (message?.type === "SET_FLOATING_REMOTE_UI") {
      void (async () => {
        const tabId =
          typeof sender.tab?.id === "number"
            ? sender.tab.id
            : await getActiveTabId();
        const data = await handleSetFloatingRemoteUi(tabId, {
          visible:
            typeof message.visible === "boolean" ? message.visible : undefined,
          expanded:
            typeof message.expanded === "boolean" ? message.expanded : undefined,
        });
        sendResponse({ ok: true, data });
      })();
      return true;
    }

    if (message?.type === "SWITCH_YOUTUBE_QUALITY") {
      void handleSwitchYouTubeQuality(
        typeof sender.tab?.id === "number" ? sender.tab.id : null,
        Number(message.height),
        String(message.sessionId || "")
      ).then((res) => sendResponse(res));
      return true;
    }

    if (message?.type === "REMOTE_COMMAND") {
      void handleRemoteCommand(
        typeof sender.tab?.id === "number" ? sender.tab.id : null,
        message.command as RemoteCommandType,
        message.value
      ).then((res) => sendResponse(res));
      return true;
    }

    if (message?.type === "GET_YOUTUBE_COOKIES") {
      if (sender.tab) {
        sendResponse({ ok: false, error: "forbidden" });
        return false;
      }
      void exportYouTubeCookiesNetscape().then((cookiesTxt) => {
        sendResponse({ ok: true, cookiesTxt: cookiesTxt || "" });
      });
      return true;
    }

    if (message?.type === "GET_ACTIVE_TAB_SNAPSHOT") {
      void collectActiveTabSnapshot().then((snapshot) => {
        sendResponse(snapshot ? { ok: true, data: snapshot } : { ok: false });
      });
      return true;
    }

    if (message?.type === "CLEAR_TAB_SNIFF" && typeof message.tabId === "number") {
      void enqueueTabMutation(message.tabId, async () => {
        await saveTabMedia(message.tabId, []);
      }).then(() => sendResponse({ ok: true }));
      return true;
    }

    if (message?.type === "CAST_MAGNET_FROM_PAGE") {
      void (async () => {
        try {
          const client = await getGatewayClient();
          const status = await client.castMagnet({
            magnet_uri: String(message.magnetUri || ""),
            title: String(message.title || ""),
            subtitle_mode: "auto",
          });
          const originTabId =
            typeof sender.tab?.id === "number" ? sender.tab.id : null;
          await activateCastSession(status, originTabId, true);
          sendResponse({ ok: true, data: status });
        } catch (err) {
          sendResponse({
            ok: false,
            error: err instanceof Error ? err.message : "Cast failed",
          });
        }
      })();
      return true;
    }

    return false;
  });
});
