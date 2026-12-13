import {
  GatewayClient,
  isLoopbackGatewayUrl,
  normalizeGatewayUrl,
  type ActiveCastJob,
  type CastJobKind,
  type PlaybackStatus,
} from "@sniffcast/shared";
import { fireAndForget, sendMessage, type CastJobUpdate } from "@/lib/runtime/messaging";
import {
  getConfiguredGatewayUrl,
  loadStoredCastJob,
  saveStoredCastJob,
} from "@/lib/runtime/storage";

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

export async function persistActiveCastJob(job: ActiveCastJob | null): Promise<void> {
  activeCastJob = job;
  await saveStoredCastJob(job);
}

export async function loadActiveCastJob(): Promise<ActiveCastJob | null> {
  let job = activeCastJob;
  if (!job) {
    job = await loadStoredCastJob();
    if (job && typeof job === "object") {
      activeCastJob = job;
    } else {
      job = null;
    }
  }

  if (job && Date.now() - (job.startedAt || 0) > STALE_CAST_JOB_MS) {
    clearCastErrorTimer();
    await persistActiveCastJob(null);
    return null;
  }
  return job;
}

/** Notify any open popup / sidepanel; silently ignored when none is listening. */
export function broadcastCastJobUpdate(update: CastJobUpdate): void {
  fireAndForget(() => sendMessage("CAST_JOB_UPDATED", update));
}

export async function exportYouTubeCookiesNetscape(): Promise<string | undefined> {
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

export async function resolveGatewayUrl(overrideUrl?: unknown): Promise<string> {
  const override = typeof overrideUrl === "string" ? normalizeGatewayUrl(overrideUrl) : "";
  return override || (await getConfiguredGatewayUrl());
}

export async function getGatewayClient(overrideUrl?: string): Promise<GatewayClient> {
  return new GatewayClient(await resolveGatewayUrl(overrideUrl));
}

/** Only attach browser cookies when the gateway runs on this machine (loopback). */
export async function youtubeCookiesFor(gatewayUrl: string): Promise<string | undefined> {
  return isLoopbackGatewayUrl(gatewayUrl) ? exportYouTubeCookiesNetscape() : undefined;
}

/**
 * Single cast pipeline used by START_CAST, the context menu and in-page magnet buttons.
 * YouTube jobs additionally get local cookies + client-side elapsed time.
 */
export async function executeCastJob(
  kind: CastJobKind,
  payload: Record<string, unknown>,
  gatewayUrl: string,
  startedAt: number,
  deviceTarget?: string
): Promise<PlaybackStatus> {
  const client = new GatewayClient(gatewayUrl);
  const finalPayload =
    kind === "youtube"
      ? {
          ...payload,
          client_elapsed_ms: Math.max(0, Math.min(120_000, Date.now() - startedAt)),
          cookies_txt: await youtubeCookiesFor(gatewayUrl),
        }
      : payload;
  return client.castJob(kind, finalPayload, deviceTarget);
}
