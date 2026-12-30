import type {
  PlaybackStatus,
  SniffInputKind,
  SniffJobState,
} from "@sniffcast/shared";

export { normalizeHeights as normalizeAvailableHeights } from "@sniffcast/shared/constants";
export {
  MASTER_VARIANT_VALUE,
  buildYouTubeQualityOptions,
  formatMediaBadgeLabel,
  formatVariantLabel,
  getSwitchableYouTubeHeights,
  hasSeparateAudioRendition,
  resolveSelectedVariantValue,
  resolveVariantHeight,
  resolveVariantUrlForCast,
  type BuildYouTubeQualityOptionsConfig,
  type QualityOption,
} from "@sniffcast/shared/helpers/media";

const ACTIVE_TRANSPORT_STATES = new Set([
  "PLAYING",
  "PAUSED_PLAYBACK",
  "TRANSITIONING",
  "BUFFERING",
  "LOADING",
]);

export interface PlaybackBadgeInfo {
  label: string;
  dotClass: string;
  badgeVariant: "secondary" | "destructive";
}

export function isSniffJobActive(status?: SniffJobState | null): boolean {
  return status === "queued" || status === "running";
}

export function getSniffInputKindLabel(kind: SniffInputKind): string {
  switch (kind) {
    case "youtube":
      return "YouTube 视频";
    case "magnet":
      return "磁力资源";
    case "direct_media":
      return "媒体直链";
    case "webpage":
      return "网页嗅探";
  }
}

export function resolvePlaybackBadgeInfo(
  transportState: string | undefined,
  wsConnected: boolean
): PlaybackBadgeInfo {
  if (!wsConnected && !transportState) {
    return {
      label: "连接中",
      dotClass: "bg-amber-500",
      badgeVariant: "secondary",
    };
  }
  switch (transportState) {
    case "PLAYING":
      return {
        label: "正在播放",
        dotClass: "bg-emerald-500 animate-pulse",
        badgeVariant: "secondary",
      };
    case "PAUSED_PLAYBACK":
      return {
        label: "已暂停",
        dotClass: "bg-amber-500",
        badgeVariant: "secondary",
      };
    case "TRANSITIONING":
    case "BUFFERING":
    case "LOADING":
      return {
        label: "缓冲中",
        dotClass: "bg-amber-500 animate-pulse",
        badgeVariant: "secondary",
      };
    default:
      return {
        label: "空闲",
        dotClass: "bg-muted-foreground",
        badgeVariant: "secondary",
      };
  }
}

export function hasActivePlayback(status: PlaybackStatus | null): boolean {
  if (!status?.media?.url) return false;
  return ACTIVE_TRANSPORT_STATES.has(status.transport_state);
}

const WS_READY_STATE_OPEN = 1;

export interface SniffWsLike {
  readyState: number;
  send: (data: string) => void;
}

export function buildSniffSubscribeFrame(jobId: string): string {
  return JSON.stringify({ type: "subscribe_sniff", job_id: jobId });
}

export function sendSniffSubscribe(
  ws: SniffWsLike | null | undefined,
  jobId: string | null | undefined
): boolean {
  if (!ws || !jobId || ws.readyState !== WS_READY_STATE_OPEN) {
    return false;
  }
  try {
    ws.send(buildSniffSubscribeFrame(jobId));
    return true;
  } catch {
    return false;
  }
}

export function shouldAcceptSniffJobUpdate(
  activeJobId: string | null,
  incomingJobId: string | null | undefined
): boolean {
  return Boolean(activeJobId) && activeJobId === incomingJobId;
}

export function isSniffJobNotFoundError(err: unknown): boolean {
  return (
    err instanceof Error &&
    "status" in err &&
    (err as { status?: unknown }).status === 404
  );
}

export const WS_RECONNECT_BACKOFF_MS: readonly number[] = [
  2000, 4000, 8000, 15000, 30000,
];

export function getWsReconnectDelayMs(attempt: number): number {
  const idx = Number.isFinite(attempt) && attempt > 0 ? Math.floor(attempt) : 0;
  return WS_RECONNECT_BACKOFF_MS[
    Math.min(idx, WS_RECONNECT_BACKOFF_MS.length - 1)
  ];
}

export function shouldScheduleWsReconnect(visibilityState?: string): boolean {
  return visibilityState !== "hidden";
}
