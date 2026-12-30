import type { DlnaDevice } from "@sniffcast/shared";

export {
  resolveScanOutcome,
  type PendingCastState,
  type ScanGateOutcome,
} from "@sniffcast/shared/helpers/devices";

export type RequireDeviceFn = (resume?: (device: DlnaDevice) => void, label?: string) => void;

export const REMOTE_AUTO_SCAN_COOLDOWN_MS = 12_000;

export interface SilentScanDecisionInput {
  hasSelectedDevice: boolean;
  connected: boolean;
  scanning: boolean;
  lastAttemptAt: number;
  now: number;
  cooldownMs?: number;
}

export function shouldTriggerSilentScan({
  hasSelectedDevice,
  connected,
  scanning,
  lastAttemptAt,
  now,
  cooldownMs = REMOTE_AUTO_SCAN_COOLDOWN_MS,
}: SilentScanDecisionInput): boolean {
  if (scanning) return false;
  if (hasSelectedDevice && connected) return false;
  if (lastAttemptAt > 0 && now - lastAttemptAt < cooldownMs) return false;
  return true;
}
