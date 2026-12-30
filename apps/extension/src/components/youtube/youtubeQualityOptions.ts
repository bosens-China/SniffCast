import {
  buildYouTubeQualityOptions,
  normalizeHeights,
  type QualityOption,
} from "@sniffcast/shared";

export { normalizeHeights, type QualityOption };

const EXTENSION_FALLBACK_QUALITY_OPTIONS: readonly QualityOption[] = [
  { value: "best", label: "最高原画" },
  { value: "4k", label: "最高 4K" },
  { value: "1440p", label: "最高 2K" },
  { value: "1080p", label: "1080p FHD" },
  { value: "720p", label: "720p HD" },
];

export function buildQualityOptions(
  heights: number[],
  isDetecting: boolean
): QualityOption[] {
  return buildYouTubeQualityOptions(heights, {
    isDetecting,
    fallbackOptions: EXTENSION_FALLBACK_QUALITY_OPTIONS,
  });
}
