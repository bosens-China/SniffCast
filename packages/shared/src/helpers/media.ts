import {
  formatHeightLabel,
  normalizeHeights,
  SWITCHABLE_YOUTUBE_HEIGHTS,
} from "@sniffcast/shared/constants";
import type {
  MediaFormat,
  MediaVariant,
  SniffedMedia,
  StreamHealth,
  YouTubeQuality,
} from "../types";

export const MASTER_VARIANT_VALUE = "__master__";

export interface QualityOption {
  value: YouTubeQuality;
  label: string;
}

export interface BuildYouTubeQualityOptionsConfig {
  isDetecting?: boolean;
  fallbackOptions?: readonly QualityOption[];
}

const DEFAULT_FALLBACK_QUALITY_OPTIONS: readonly QualityOption[] = [
  { value: "best", label: "最佳画质" },
  { value: "4k", label: "4K UHD" },
  { value: "1440p", label: "2K 1440p" },
  { value: "1080p", label: "1080p FHD" },
  { value: "720p", label: "720p HD" },
];

export function buildYouTubeQualityOptions(
  rawHeights?: readonly number[] | null,
  config?: BuildYouTubeQualityOptionsConfig
): QualityOption[] {
  const heights = normalizeHeights(rawHeights);
  if (heights.length === 0) {
    if (config?.isDetecting) {
      return [{ value: "best", label: "自动最高画质（侦测中...）" }];
    }
    return [...(config?.fallbackOptions ?? DEFAULT_FALLBACK_QUALITY_OPTIONS)];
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
  const tier = height ? formatHeightLabel(height) : "";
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

export function getSwitchableYouTubeHeights(
  health: StreamHealth | null | undefined
): number[] {
  if (!health?.available_heights?.length) return [];
  const normalized = normalizeHeights(health.available_heights);
  return normalized.filter(
    (h) => SWITCHABLE_YOUTUBE_HEIGHTS.includes(h) || h === health.height
  );
}
