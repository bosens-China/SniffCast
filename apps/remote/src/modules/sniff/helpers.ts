import type {
  MediaFormat,
  MediaVariant,
  PlaybackStatus,
  SniffInputKind,
  SniffJobState,
  SniffedMedia,
  StreamHealth,
  YouTubeQuality,
} from "@sniffcast/shared";

export const MASTER_VARIANT_VALUE = "__master__";

const SWITCHABLE_HEIGHTS: readonly number[] = [2160, 1440, 1080, 720];

const ACTIVE_TRANSPORT_STATES = new Set([
  "PLAYING",
  "PAUSED_PLAYBACK",
  "TRANSITIONING",
  "BUFFERING",
  "LOADING",
]);

export interface QualityOption {
  value: YouTubeQuality;
  label: string;
}

export interface PlaybackBadgeInfo {
  label: string;
  dotClass: string;
  badgeVariant: "secondary" | "destructive";
}

function formatHeight(height: number): string {
  if (height >= 2160) return "4K";
  if (height >= 1440) return "2K";
  return `${height}p`;
}

export function normalizeAvailableHeights(
  heights?: readonly unknown[] | null
): number[] {
  if (!Array.isArray(heights) || heights.length === 0) return [];
  const valid = heights.filter(
    (h): h is number => typeof h === "number" && Number.isFinite(h) && h > 0
  );
  return Array.from(new Set(valid)).sort((a, b) => b - a);
}

export function buildYouTubeQualityOptions(
  rawHeights?: readonly number[] | null
): QualityOption[] {
  const heights = normalizeAvailableHeights(rawHeights);
  if (heights.length === 0) {
    return [
      { value: "best", label: "最佳画质" },
      { value: "4k", label: "4K UHD" },
      { value: "1440p", label: "2K 1440p" },
      { value: "1080p", label: "1080p FHD" },
      { value: "720p", label: "720p HD" },
    ];
  }

  const options: QualityOption[] = [];
  if (heights.some((h) => h >= 2160)) {
    options.push({ value: "4k", label: "4K UHD" });
  }
  if (heights.some((h) => h >= 1440 && h < 2160)) {
    options.push({ value: "1440p", label: "2K 1440p" });
  }
  if (heights.some((h) => h >= 1080 && h < 1440)) {
    options.push({ value: "1080p", label: "1080p FHD" });
  }
  if (heights.some((h) => h >= 720 && h < 1080)) {
    options.push({ value: "720p", label: "720p HD" });
  }

  if (options.length === 0) {
    return [{ value: "best", label: `${heights[0]}p (最高)` }];
  }

  options[0] = {
    ...options[0],
    label: `${options[0].label} (最高)`,
  };
  return options;
}

export function hasSeparateAudioRendition(manifestText?: string): boolean {
  if (!manifestText) return false;
  return /#EXT-X-MEDIA:[^\r\n]*TYPE=AUDIO/i.test(manifestText);
}

export function resolveSelectedVariantValue(
  item: SniffedMedia,
  pickedValue?: string
): string | null {
  const variants = item.variants;
  if (!variants || variants.length <= 1) return null;
  if (
    pickedValue === MASTER_VARIANT_VALUE ||
    (pickedValue && variants.some((v) => v.url === pickedValue))
  ) {
    return pickedValue;
  }
  if (hasSeparateAudioRendition(item.manifestText)) {
    return MASTER_VARIANT_VALUE;
  }
  return variants[0].url;
}

export function resolveVariantUrlForCast(
  item: SniffedMedia,
  selectedValue: string | null
): string | undefined {
  if (!selectedValue || selectedValue === MASTER_VARIANT_VALUE) {
    return undefined;
  }
  return selectedValue === item.url ? undefined : selectedValue;
}

export function resolveVariantHeight(variant: MediaVariant): number | undefined {
  if (typeof variant.height === "number" && variant.height > 0) {
    return variant.height;
  }
  if (variant.resolution) {
    const match = variant.resolution.match(/(\d+)\s*[xX×]\s*(\d+)/);
    if (match) {
      const h = Number(match[2]);
      if (Number.isFinite(h) && h > 0) return h;
    }
  }
  return undefined;
}

export function formatVariantLabel(
  variant: MediaVariant,
  index: number
): string {
  const height = resolveVariantHeight(variant);
  const tier = height ? formatHeight(height) : "";
  if (tier && variant.resolution) return `${tier} · ${variant.resolution}`;
  if (variant.resolution) return variant.resolution;
  if (tier) return tier;
  if (variant.bandwidth && variant.bandwidth > 0) {
    return `${(variant.bandwidth / 1_000_000).toFixed(1)} Mbps`;
  }
  return `清晰度 ${index + 1}`;
}

export function formatMediaBadgeLabel(format: MediaFormat): string {
  switch (format) {
    case "hls":
      return "HLS · m3u8";
    case "mp4":
      return "MP4";
    case "mkv":
      return "MKV";
    case "flv":
      return "FLV";
    case "dash":
      return "DASH";
    default:
      return "VIDEO";
  }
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

export function getSwitchableYouTubeHeights(
  health: StreamHealth | null | undefined
): number[] {
  if (!health?.available_heights?.length) return [];
  const normalized = normalizeAvailableHeights(health.available_heights);
  return normalized.filter(
    (h) => SWITCHABLE_HEIGHTS.includes(h) || h === health.height
  );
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
