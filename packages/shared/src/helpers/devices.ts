import type { DlnaDevice } from "../types";

export interface PendingCastState {
  label: string;
  phase: "scanning" | "selecting";
}

export type ScanGateOutcome =
  | { action: "cast"; device: DlnaDevice; needsSelect: boolean }
  | { action: "pick"; reason: "multiple" | "empty" };

export function resolveScanOutcome(
  result: { devices: DlnaDevice[]; selected: DlnaDevice | null } | null
): ScanGateOutcome {
  if (result?.selected) {
    return { action: "cast", device: result.selected, needsSelect: false };
  }
  const devices = result?.devices ?? [];
  if (devices.length === 1) {
    return { action: "cast", device: devices[0], needsSelect: true };
  }
  if (devices.length > 1) {
    return { action: "pick", reason: "multiple" };
  }
  return { action: "pick", reason: "empty" };
}
