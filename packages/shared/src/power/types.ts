export type PowerAction = "shutdown" | "hibernate";

export type HostPlatform = "windows" | "macos" | "linux" | "unknown";

export interface PowerActionCapability {
  action: PowerAction;
  label: string;
  description: string;
  supported: boolean;
  reason: string;
}

export interface ScheduledPowerTask {
  action: PowerAction;
  label: string;
  delay_seconds: number;
  scheduled_at: number;
  execute_at: number;
}

export interface PowerStatus {
  platform: HostPlatform;
  hostname: string;
  in_container: boolean;
  actions: PowerActionCapability[];
  pending: ScheduledPowerTask | null;
  last_error: string;
}

export interface PowerSchedulePayload {
  action: PowerAction;
  delay_seconds?: number;
}
