import {
  heightToYouTubeQuality,
  type RemoteCommandType,
} from "@sniffcast/shared";
import {
  buildRemotePayloadForTab,
  deviceKeyToTarget,
  hasAnyActiveSessions,
  isSessionPlaybackActive,
  markDeviceOffline,
  removeTabCastSession,
  type RemoteSessionsState,
} from "@/lib/remoteSessions";
import type { OkResult, RemoteCommandResult } from "@/lib/runtime/messaging";
import { getGatewayClient, youtubeCookiesFor } from "./castRunner";
import {
  broadcastCastSessions,
  bumpSessionRevision,
  ensureRemotePoller,
  getActiveTabId,
  getRemoteSessions,
  isSwitchingYouTubeQuality,
  pushRemoteStateToTab,
  saveRemoteSessions,
  setSwitchingYouTubeQuality,
  stopRemotePoller,
} from "./remoteHub";

export async function handleRemoteCommand(
  tabId: number | null,
  command: RemoteCommandType,
  value?: number | boolean
): Promise<RemoteCommandResult> {
  bumpSessionRevision();
  const resolvedTabId = tabId ?? (await getActiveTabId());
  let state = await getRemoteSessions();
  const session =
    resolvedTabId !== null ? state.byTab[resolvedTabId] : undefined;

  if (resolvedTabId === null || !session) {
    if (resolvedTabId !== null) {
      await pushRemoteStateToTab(resolvedTabId, state);
    }
    return { ok: false, error: "当前标签页的投屏已失效" };
  }

  try {
    const client = await getGatewayClient();
    const nextStatus = await client.sendCommand(
      command,
      value,
      deviceKeyToTarget(session.deviceKey)
    );
    state = await getRemoteSessions();
    if (command === "stop") {
      state = removeTabCastSession(state, resolvedTabId);
      bumpSessionRevision();
      await saveRemoteSessions(state);
      if (!hasAnyActiveSessions(state)) {
        stopRemotePoller();
      }
      await pushRemoteStateToTab(resolvedTabId, state);
      broadcastCastSessions(state);
      return { ok: true, data: buildRemotePayloadForTab(state, resolvedTabId) };
    }

    const latestSession = state.byTab[resolvedTabId] ?? session;
    state = {
      byTab: {
        ...state.byTab,
        [resolvedTabId]: {
          ...latestSession,
          status: nextStatus,
          gatewayOnline: true,
        },
      },
    };
    bumpSessionRevision();
    await saveRemoteSessions(state);
    if (isSessionPlaybackActive(state.byTab[resolvedTabId])) {
      ensureRemotePoller();
    }
    await pushRemoteStateToTab(resolvedTabId, state);
    broadcastCastSessions(state);
    return { ok: true, data: buildRemotePayloadForTab(state, resolvedTabId) };
  } catch (err) {
    state = await getRemoteSessions();
    state = markDeviceOffline(state, session.deviceKey).nextState;
    bumpSessionRevision();
    await saveRemoteSessions(state);
    await pushRemoteStateToTab(resolvedTabId, state);
    return {
      ok: false,
      error: err instanceof Error ? err.message : "Remote command failed",
    };
  }
}

export async function handleSwitchYouTubeQuality(
  tabId: number | null,
  height: number,
  sessionId: string
): Promise<OkResult> {
  if (isSwitchingYouTubeQuality()) {
    return { ok: false, error: "正在切换画质，请稍候" };
  }
  setSwitchingYouTubeQuality(true);
  bumpSessionRevision();
  try {
    const resolvedTabId = tabId ?? (await getActiveTabId());
    const state = await getRemoteSessions();
    const session =
      resolvedTabId !== null ? state.byTab[resolvedTabId] : undefined;
    const current = session?.status;
    const health = current?.stream_health;
    const quality = heightToYouTubeQuality(height);

    if (
      resolvedTabId === null ||
      !session ||
      !quality ||
      current?.media.source_type !== "youtube" ||
      !current.media.upstream_url ||
      !health?.session_id ||
      health.session_id !== sessionId ||
      !health.available_heights?.includes(height)
    ) {
      throw new Error("画质或投屏会话已变化，请刷新后重试");
    }

    const client = await getGatewayClient();
    const target = deviceKeyToTarget(session.deviceKey);
    const status = await client.castYouTube({
      url: current.media.upstream_url,
      quality,
      resume_session_id: health.session_id,
      sponsorblock: true,
      cookies_txt: await youtubeCookiesFor(client.getBaseUrl()),
      ...(target ? { device_target: target } : {}),
    });

    const latest = await getRemoteSessions();
    const currentTabSession = latest.byTab[resolvedTabId];
    if (currentTabSession) {
      const updated: RemoteSessionsState = {
        byTab: {
          ...latest.byTab,
          [resolvedTabId]: {
            ...currentTabSession,
            status,
            gatewayOnline: true,
            lastCastStartedAt: Date.now(),
          },
        },
      };
      bumpSessionRevision();
      await saveRemoteSessions(updated);
      ensureRemotePoller();
      await pushRemoteStateToTab(resolvedTabId, updated);
      broadcastCastSessions(updated);
    }
    return { ok: true };
  } catch (err) {
    return {
      ok: false,
      error: err instanceof Error ? err.message : "切换画质失败",
    };
  } finally {
    setSwitchingYouTubeQuality(false);
  }
}
