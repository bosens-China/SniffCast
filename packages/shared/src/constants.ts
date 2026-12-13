import type { ThemeMode, YouTubeQuality } from "./types";

export const DEFAULT_TORRSERVER_CACHE_MB = 1024;

export type TestCastMode = "mp4" | "mkv_softsub" | "mp4_ext_srt";

export interface TestCastModeOption {
  mode: TestCastMode;
  label: string;
  shortLabel: string;
}

export const TEST_CAST_MODES: readonly TestCastModeOption[] = [
  { mode: "mp4", label: "测试 MP4", shortLabel: "测 MP4" },
  { mode: "mkv_softsub", label: "测试 MKV 内嵌字幕", shortLabel: "测 MKV 内嵌字幕" },
  { mode: "mp4_ext_srt", label: "测试 MP4 + 外挂 SRT", shortLabel: "测 MP4+外挂SRT" },
];

export interface CapabilityLabel {
  key: string;
  label: string;
  /** Present only for the compact subset rendered in the extension settings dialog. */
  shortLabel?: string;
}

export const CAPABILITY_LABELS: readonly CapabilityLabel[] = [
  { key: "mp4", label: "MP4 容器", shortLabel: "MP4" },
  { key: "mkv", label: "MKV (Matroska)", shortLabel: "MKV" },
  { key: "hls_m3u8", label: "HLS (.m3u8)", shortLabel: "HLS m3u8" },
  { key: "mpeg_ts", label: "MPEG-TS", shortLabel: "MPEG-TS" },
  { key: "webm", label: "WebM" },
  { key: "flv", label: "FLV" },
  { key: "hevc_h265", label: "H.265 / HEVC", shortLabel: "H.265" },
  { key: "vp9", label: "VP9", shortLabel: "VP9" },
  { key: "av1", label: "AV1", shortLabel: "AV1" },
  { key: "subtitle_srt", label: "SRT 字幕声明", shortLabel: "SRT 字幕" },
  { key: "subtitle_ass", label: "ASS/SSA 字幕声明" },
  { key: "subtitle_vtt", label: "WebVTT 字幕声明" },
];

export const THEME_MODE_LABELS: Record<ThemeMode, string> = {
  system: "跟随系统",
  light: "浅色",
  dark: "深色",
};

export function isThemeMode(value: unknown): value is ThemeMode {
  return value === "system" || value === "light" || value === "dark";
}

/** Unique, positive, finite heights sorted from highest to lowest. */
export function normalizeHeights(heights?: readonly unknown[] | null): number[] {
  if (!Array.isArray(heights) || heights.length === 0) return [];
  const valid = heights.filter(
    (h): h is number => typeof h === "number" && Number.isFinite(h) && h > 0
  );
  return Array.from(new Set(valid)).sort((a, b) => b - a);
}

/** Human label for a video height: 2160 → "4K", 1440 → "2K", otherwise "<h>p". */
export function formatHeightLabel(height: number): string {
  if (height >= 2160) return "4K";
  if (height >= 1440) return "2K";
  return `${height}p`;
}

const HEIGHT_TO_QUALITY: Record<number, YouTubeQuality> = {
  2160: "4k",
  1440: "1440p",
  1080: "1080p",
  720: "720p",
};

/** Exact YouTube quality tier for a switchable height, or null when unsupported. */
export function heightToYouTubeQuality(height: number): YouTubeQuality | null {
  return HEIGHT_TO_QUALITY[height] ?? null;
}

export const SWITCHABLE_YOUTUBE_HEIGHTS: readonly number[] = [2160, 1440, 1080, 720];
