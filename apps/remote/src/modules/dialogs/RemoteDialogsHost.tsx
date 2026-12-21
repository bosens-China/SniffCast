import type {
  CatalogYouTubeItem,
  PlaybackStatus,
  YouTubeQuality,
} from "@sniffcast/shared";
import { YouTubeOptionsDialog } from "@/modules/cast/YouTubeOptionsDialog";
import type { SourceConnectivityState } from "@/modules/connectivity/useSourceConnectivity";
import type { useRemoteGateway } from "@/modules/hooks/useRemoteGateway";
import type { useTorrServerGate } from "@/modules/hooks/useTorrServerGate";
import { HostPowerDialog } from "@/modules/power/HostPowerDialog";
import type { useHostPower } from "@/modules/power/useHostPower";
import { CapabilitiesDialog } from "./CapabilitiesDialog";
import { DeviceManagementSheet } from "./DeviceManagementSheet";
import { GatewaySettingsDialog } from "./GatewaySettingsDialog";
import { TorrServerInstallDialog } from "./TorrServerInstallDialog";

type GatewayController = ReturnType<typeof useRemoteGateway>;
type HostPowerController = ReturnType<typeof useHostPower>;
type TorrGateController = ReturnType<typeof useTorrServerGate>;

interface RemoteDialogsHostProps {
  gateway: GatewayController;
  power: HostPowerController;
  torrGate: TorrGateController;
  ytOptionsItem: CatalogYouTubeItem | null;
  onCloseYtOptions: () => void;
  onCastYouTubeWithOptions: (
    item: CatalogYouTubeItem,
    options: { quality: YouTubeQuality; sponsorblock: boolean }
  ) => void;
  onOpenYouTubeInSniff: (item: CatalogYouTubeItem) => void;
  devicesOpen: boolean;
  onDevicesOpenChange: (open: boolean) => void;
  capsOpen: boolean;
  onCapsOpenChange: (open: boolean) => void;
  settingsOpen: boolean;
  onSettingsOpenChange: (open: boolean) => void;
  onCastSuccess: (status: PlaybackStatus) => void;
  onSettingsSaved: () => void;
  connectivity: SourceConnectivityState;
  onToast: (message: string, isError?: boolean) => void;
}

export function RemoteDialogsHost({
  gateway,
  power,
  torrGate,
  ytOptionsItem,
  onCloseYtOptions,
  onCastYouTubeWithOptions,
  onOpenYouTubeInSniff,
  devicesOpen,
  onDevicesOpenChange,
  capsOpen,
  onCapsOpenChange,
  settingsOpen,
  onSettingsOpenChange,
  onCastSuccess,
  onSettingsSaved,
  connectivity,
  onToast,
}: RemoteDialogsHostProps) {
  return (
    <>
      <YouTubeOptionsDialog
        item={ytOptionsItem}
        onOpenChange={(open) => {
          if (!open) onCloseYtOptions();
        }}
        onCast={onCastYouTubeWithOptions}
        onOpenInSniff={onOpenYouTubeInSniff}
      />
      <DeviceManagementSheet
        open={devicesOpen}
        onOpenChange={onDevicesOpenChange}
        devices={gateway.devices}
        selectedDevice={gateway.selectedDevice}
        connected={gateway.devicesConnected}
        onDevicesUpdated={gateway.updateDevicesState}
        onStatusUpdated={gateway.applyPlaybackStatus}
        onCastSuccess={onCastSuccess}
        onOpenCapabilities={() => onCapsOpenChange(true)}
        onToast={onToast}
      />
      <CapabilitiesDialog open={capsOpen} onOpenChange={onCapsOpenChange} />
      <HostPowerDialog
        open={power.dialogOpen}
        onOpenChange={power.setDialogOpen}
        status={power.powerStatus}
        remainingSeconds={power.remainingSeconds}
        executedNotice={power.executedNotice}
        loading={power.loading}
        busy={power.busy}
        onSchedule={power.schedulePower}
        onCancel={power.cancelPower}
      />
      <GatewaySettingsDialog
        open={settingsOpen}
        onOpenChange={onSettingsOpenChange}
        authStatus={gateway.authStatus}
        authBusy={gateway.authBusy}
        onRefreshAuth={gateway.refreshAuthStatus}
        onOpenAuthWindow={() => gateway.openAuthWindow()}
        onCompleteAuth={() => gateway.completeAuth()}
        onClearAuth={gateway.clearAuth}
        onSaved={onSettingsSaved}
        connectivity={connectivity}
        onToast={onToast}
      />
      <TorrServerInstallDialog
        open={torrGate.open}
        onOpenChange={torrGate.handleOpenChange}
        status={gateway.torrserverStatus}
        pendingLabel={torrGate.pendingLabel}
        onStatusChange={gateway.setTorrserverStatus}
        onReady={torrGate.handleReady}
        onToast={onToast}
      />
    </>
  );
}
