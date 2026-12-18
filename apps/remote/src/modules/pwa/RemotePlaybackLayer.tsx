import type {
  DlnaDevice,
  PlaybackStatus,
  ScheduledPowerTask,
} from "@sniffcast/shared";
import { FocusRemoteOverlay } from "@/modules/player/FocusRemoteOverlay";
import { MobileRemoteDock } from "@/modules/player/MobileRemoteDock";
import type { ScreenWakeLockState } from "./useScreenWakeLock";

interface RemotePlaybackLayerProps {
  showDock: boolean;
  miniExpanded: boolean;
  focusModeOpen: boolean;
  status: PlaybackStatus | null;
  selectedDevice: DlnaDevice | null;
  wsConnected: boolean;
  wakeLock: ScreenWakeLockState;
  powerPending: ScheduledPowerTask | null;
  powerRemainingSeconds: number;
  onExpandMini: () => void;
  onCollapseMini: () => void;
  onEnterFocusMode: () => void;
  onExitFocusMode: () => void;
  onOpenPower: () => void;
  onOpenDevices: () => void;
  onRetryConnection: () => void;
  onStatusUpdated: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function RemotePlaybackLayer({
  showDock,
  miniExpanded,
  focusModeOpen,
  status,
  selectedDevice,
  wsConnected,
  wakeLock,
  powerPending,
  powerRemainingSeconds,
  onExpandMini,
  onCollapseMini,
  onEnterFocusMode,
  onExitFocusMode,
  onOpenPower,
  onOpenDevices,
  onRetryConnection,
  onStatusUpdated,
  onToast,
}: RemotePlaybackLayerProps) {
  return (
    <>
      <MobileRemoteDock
        visible={showDock}
        expanded={miniExpanded && !focusModeOpen}
        status={status}
        selectedDevice={selectedDevice}
        wsConnected={wsConnected}
        wakeLock={wakeLock}
        onExpand={onExpandMini}
        onCollapse={onCollapseMini}
        onEnterFocusMode={onEnterFocusMode}
        onStatusUpdated={onStatusUpdated}
        onToast={onToast}
      />

      <FocusRemoteOverlay
        open={focusModeOpen}
        status={status}
        selectedDevice={selectedDevice}
        wsConnected={wsConnected}
        wakeLock={wakeLock}
        powerPending={powerPending}
        powerRemainingSeconds={powerRemainingSeconds}
        onOpenPower={onOpenPower}
        onOpenDevices={onOpenDevices}
        onRetryConnection={onRetryConnection}
        onExit={onExitFocusMode}
        onStatusUpdated={onStatusUpdated}
        onToast={onToast}
      />
    </>
  );
}
