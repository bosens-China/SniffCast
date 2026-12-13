import { normalizeHeights, type YouTubeQuality } from "@sniffcast/shared";

export { normalizeHeights };

export interface QualityOption {
  value: YouTubeQuality;
  label: string;
}

export function buildQualityOptions(
  heights: number[],
  isDetecting: boolean
): QualityOption[] {
  if (heights.length === 0) {
    if (isDetecting) {
      return [{ value: "best", label: "自动最高画质（侦测中...）" }];
    }
    return [
      { value: "best", label: "最高原画" },
      { value: "4k", label: "最高 4K" },
      { value: "1440p", label: "最高 2K" },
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
    const maxHeight = heights[0];
    return [{ value: "best", label: `${maxHeight}p (最高)` }];
  }

  options[0] = {
    ...options[0],
    label: `${options[0].label} (最高)`,
  };
  return options;
}
