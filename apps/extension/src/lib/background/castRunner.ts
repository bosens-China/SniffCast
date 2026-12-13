import {
  GatewayClient,
  isLoopbackGatewayUrl,
  type ActiveCastJob,
  type CastDirectPayload,
  type CastJobKind,
  type CastMagnetPayload,
  type CastProxyPayload,
  type CastYouTubePayload,
  type PlaybackStatus,
  type RemoteCommandType,
} from "@sniffcast/shared";

const ACTIVE_CAST_JOB_KEY = "sniffcast_active_cast_job";
const GATEWAY_CACHE_KEY = "sniffcast_cached_state";
const STALE_CAST_JOB_MS = 60_000;
export const ERROR_CAST_JOB_TTL_MS = 15_000;

let activeCastJob: ActiveCastJob | null = null;
let activeCastErrorTimer: ReturnType<typeof setTimeout> | null = null;

export function clearCastErrorTimer(): void {
  if (activeCastErrorTimer !== null) {
    clearTimeout(activeCastErrorTimer);
    activeCastErrorTimer = null;
  }
}

export function scheduleCastErrorCleanup(failedJobId: string): void {
  clearCastErrorTimer();
  activeCastErrorTimer = setTimeout(() => {
    activeCastErrorTimer = null;
    if (activeCastJob?.id === failedJobId) {
      void persistActiveCastJob(null).then(() => {
        broadcastCastJobUpdate({ job: null });
      });
    }
  }, ERROR_CAST_JOB_TTL_MS);
}

export async function persistActiveCastJob(
  job: ActiveCastJob | null
): Promise<void> {
  activeCastJob = job;
  try {
    if (job) {
      await chrome.storage.session.set({ [ACTIVE_CAST_JOB_KEY]: job });
    } else {
      await chrome.storage.session.remove(ACTIVE_CAST_JOB_KEY);
    }
  } catch {
    // ignore storage errors
  }
}

export async function loadActiveCastJob(): Promise<ActiveCastJob | null> {
  let job = activeCastJob;
  if (!job) {
    try {
      const res = await chrome.storage.session.get(ACTIVE_CAST_JOB_KEY);
      const raw = res[ACTIVE_CAST_JOB_KEY];
      if (raw && typeof raw === "object") {
        job = raw as ActiveCastJob;
        activeCastJob = job;
      }
    } catch {
      return null;
    }
  }

  if (job) {
    const ageMs = Date.now() - (job.startedAt || 0);
    if (ageMs > STALE_CAST_JOB_MS) {
      clearCastErrorTimer();
      await persistActiveCastJob(null);
      return null;
    }
  }
  return job;
}

export function broadcastCastJobUpdate(payload: {
  job: ActiveCastJob | null;
  status?: PlaybackStatus;
  completedTitle?: string;
  tabId?: number;
}): void {
  try {
    void chrome.runtime
      .sendMessage({
        type: "CAST_JOB_UPDATED",
        ...payload,
      })
      .catch(() => undefined);
  } catch {
    // ignore when no popup/sidepanel listener is open
  }
}

export async function updateCachedGatewayStatus(
  status: PlaybackStatus
): Promise<void> {
  try {
    const res = await chrome.storage.local.get(GATEWAY_CACHE_KEY);
    const existing =
      res[GATEWAY_CACHE_KEY] && typeof res[GATEWAY_CACHE_KEY] === "object"
        ? (res[GATEWAY_CACHE_KEY] as Record<string, unknown>)
        : {};
    await chrome.storage.local.set({
      [GATEWAY_CACHE_KEY]: {
        ...existing,
        gatewayOnline: true,
        status,
        selectedDevice: status.device ?? existing.selectedDevice ?? null,
      },
    });
  } catch {
    // ignore storage errors
  }
}

export async function exportYouTubeCookiesNetscape(): Promise<
  string | undefined
> {
  try {
    if (!chrome.cookies?.getAll) {
      return undefined;
    }
    const cookies = await chrome.cookies.getAll({ domain: "youtube.com" });
    if (!cookies || cookies.length === 0) {
      return undefined;
    }
    const lines = [
      "# Netscape HTTP Cookie File",
      "# Exported locally by SniffCast for local yt-dlp authentication",
    ];
    for (const c of cookies) {
      const domain = c.domain || ".youtube.com";
      const includeSubdomains = domain.startsWith(".") ? "TRUE" : "FALSE";
      const path = c.path || "/";
      const secure = c.secure ? "TRUE" : "FALSE";
      const expiry =
        typeof c.expirationDate === "number" && Number.isFinite(c.expirationDate)
          ? String(Math.floor(c.expirationDate))
          : "0";
      lines.push(
        `${domain}\t${includeSubdomains}\t${path}\t${secure}\t${expiry}\t${c.name}\t${c.value}`
      );
    }
    return lines.join("\n") + "\n";
  } catch {
    return undefined;
  }
}

export async function getConfiguredGatewayUrl(): Promise<string> {
  try {
    const res = await chrome.storage.local.get("sniffcast_settings");
    const url = res?.sniffcast_settings?.gatewayUrl;
    if (typeof url === "string" && url.trim()) {
      return url.trim().replace(/\/+$/, "");
    }
  } catch {
    // ignore
  }
  return "http://127.0.0.1:8000";
}

export async function getGatewayClient(
  overrideUrl?: string
): Promise<GatewayClient> {
  const url =
    typeof overrideUrl === "string" && overrideUrl.trim()
      ? overrideUrl.trim().replace(/\/+$/, "")
      : await getConfiguredGatewayUrl();
  return new GatewayClient(url);
}

export async function executeCastJob(
  kind: CastJobKind,
  payload: Record<string, unknown>,
  gatewayUrl: string,
  startedAt: number,
  deviceTarget?: string
): Promise<PlaybackStatus> {
  const client = new GatewayClient(gatewayUrl);
  const resolvedDevice =
    deviceTarget ||
    (typeof payload.device_target === "string" ? payload.device_target : undefined);

  switch (kind) {
    case "youtube": {
      const cookiesTxt = isLoopbackGatewayUrl(gatewayUrl)
        ? await exportYouTubeCookiesNetscape()
        : undefined;
      const ytPayload: CastYouTubePayload = {
        client_elapsed_ms: Math.max(0, Math.min(120_000, Date.now() - startedAt)),
        url: String(payload.url || ""),
        title: typeof payload.title === "string" ? payload.title : undefined,
        quality: (payload.quality as CastYouTubePayload["quality"]) || "best",
        sponsorblock:
          typeof payload.sponsorblock === "boolean" ? payload.sponsorblock : true,
        cookies_txt: cookiesTxt,
        ...(resolvedDevice ? { device_target: resolvedDevice } : {}),
      };
      return client.castYouTube(ytPayload);
    }
    case "proxy": {
      const proxyPayload = payload as unknown as CastProxyPayload;
      return client.castProxy(
        resolvedDevice
          ? { ...proxyPayload, device_target: resolvedDevice }
          : proxyPayload
      );
    }
    case "direct":
    case "resume": {
      const directPayload = payload as unknown as CastDirectPayload;
      return client.castDirect(
        resolvedDevice
          ? { ...directPayload, device_target: resolvedDevice }
          : directPayload
      );
    }
    case "magnet": {
      const magnetPayload = payload as unknown as CastMagnetPayload;
      return client.castMagnet(
        resolvedDevice
          ? { ...magnetPayload, device_target: resolvedDevice }
          : magnetPayload
      );
    }
    case "test": {
      const mode =
        payload.mode === "mp4_ext_srt" || payload.mode === "mkv_softsub"
          ? payload.mode
          : "mp4";
      return client.castTest(mode, resolvedDevice);
    }
    default:
      throw new Error(`Unsupported cast job kind: ${String(kind)}`);
  }
}

export async function executeRemoteCommand(
  command: RemoteCommandType,
  value?: number | boolean,
  deviceTarget?: string
): Promise<PlaybackStatus> {
  const client = await getGatewayClient();
  const target =
    deviceTarget && deviceTarget !== "default" ? deviceTarget : undefined;
  switch (command) {
    case "play":
      return client.play(target);
    case "pause":
      return client.pause(target);
    case "stop":
      return client.stop(target);
    case "seek":
      return client.seek(Number(value ?? 0), target);
    case "seek_relative":
      return client.seekRelative(Number(value ?? 0), target);
    case "volume":
      return client.setVolume(Number(value ?? 0), target);
    case "mute":
      return client.setMute(Boolean(value), target);
    default:
      throw new Error(`Unsupported remote command: ${String(command)}`);
  }
}
