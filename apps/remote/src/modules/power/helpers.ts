import type { HostPlatform, ScheduledPowerTask } from "@sniffcast/shared";

export interface PowerDelayPreset {
  seconds: number;
  label: string;
}

export const DEFAULT_POWER_DELAY_SECONDS = 30;

export const POWER_DELAY_PRESETS: readonly PowerDelayPreset[] = [
  { seconds: 30, label: "30 秒" },
  { seconds: 15 * 60, label: "15 分钟" },
  { seconds: 30 * 60, label: "30 分钟" },
  { seconds: 60 * 60, label: "60 分钟" },
  { seconds: 90 * 60, label: "90 分钟" },
];

export function formatPlatformLabel(platform: HostPlatform): string {
  switch (platform) {
    case "windows":
      return "Windows";
    case "macos":
      return "macOS";
    case "linux":
      return "Linux";
    default:
      return "未知系统";
  }
}

export function formatDelayLabel(seconds: number): string {
  const safe = Math.max(0, Math.round(seconds));
  if (safe < 60) {
    return `${safe} 秒`;
  }
  const mins = Math.floor(safe / 60);
  const rem = safe % 60;
  if (rem === 0) {
    return `${mins} 分钟`;
  }
  return `${mins} 分 ${rem} 秒`;
}

export function getRemainingSeconds(
  pending: ScheduledPowerTask | null | undefined,
  nowMs: number
): number {
  if (!pending) return 0;
  return Math.max(0, Math.ceil(pending.execute_at - nowMs / 1000));
}

export function formatCountdown(remainingSeconds: number): string {
  const total = Math.max(0, Math.floor(remainingSeconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  if (hours > 0) {
    return `${hours}:${pad(minutes)}:${pad(seconds)}`;
  }
  return `${pad(minutes)}:${pad(seconds)}`;
}

export function formatClockTime(unixSeconds: number): string {
  if (!Number.isFinite(unixSeconds) || unixSeconds <= 0) return "";
  const date = new Date(unixSeconds * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

export function shouldShowExecutedOfflineNotice(
  pending: ScheduledPowerTask | null,
  wsConnected: boolean,
  nowMs: number
): boolean {
  if (!pending || wsConnected) return false;
  return pending.execute_at - nowMs / 1000 <= 5;
}
