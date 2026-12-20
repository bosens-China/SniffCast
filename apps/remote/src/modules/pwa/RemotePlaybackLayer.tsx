import type {
  DlnaDevice,
  PlaybackStatus,
  ScheduledPowerTask,
} from "@sniffcast/shared";
import { FocusRemoteOverlay } from "@/modules/player/FocusRemoteOverlay";
import { DesktopPlayerBar } from "@/modules/player/desktop/DesktopPlayerBar";
import { MobileRemoteDock } from "@/modules/player/touch/MobileRemoteDock";
import type { ScreenWakeLockState } from "./useScreenWakeLock";

interface RemotePlaybackLayerProps {
  isDesktop: boolean;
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
  onOpenActiveDetail?: () => void;
  onRetryConnection: () => void;
  onStatusUpdated: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function RemotePlaybackLayer({
  isDesktop,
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
  onOpenActiveDetail,
  onRetryConnection,
  onStatusUpdated,
  onToast,
}: RemotePlaybackLayerProps) {
  return (
    <>
      {isDesktop ? (
        <DesktopPlayerBar
          visible={showDock && !focusModeOpen}
          status={status}
          selectedDevice={selectedDevice}
          wsConnected={wsConnected}
          onEnterFocusMode={onEnterFocusMode}
          onOpenActiveDetail={onOpenActiveDetail}
          onStatusUpdated={onStatusUpdated}
          onToast={onToast}
        />
      ) : (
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
          onOpenActiveDetail={onOpenActiveDetail}
          onStatusUpdated={onStatusUpdated}
          onToast={onToast}
        />
      )}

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
        onOpenActiveDetail={onOpenActiveDetail}
        onRetryConnection={onRetryConnection}
        onExit={onExitFocusMode}
        onStatusUpdated={onStatusUpdated}
        onToast={onToast}
      />
    </>
  );
}
