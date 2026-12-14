import { useCallback, useState } from "react";
import type { PlaybackStatus } from "@sniffcast/shared";
import { History, RefreshCw } from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent, CardHeader } from "@sniffcast/ui/card";
import { cn } from "@sniffcast/ui/utils";
import { HistoryList } from "@/modules/components/HistoryList";
import { RemoteHeader } from "@/modules/components/RemoteHeader";
import { CapabilitiesDialog } from "@/modules/dialogs/CapabilitiesDialog";
import { DeviceAndTestDialog } from "@/modules/dialogs/DeviceAndTestDialog";
import { GatewaySettingsDialog } from "@/modules/dialogs/GatewaySettingsDialog";
import { HistoryDialog } from "@/modules/dialogs/HistoryDialog";
import { useRemoteGateway } from "@/modules/hooks/useRemoteGateway";
import { useRemoteTheme } from "@/modules/hooks/useRemoteTheme";
import { useRemoteToast } from "@/modules/hooks/useRemoteToast";
import { CompactRemoteCard } from "@/modules/player/CompactRemoteCard";
import { MobileRemoteDock } from "@/modules/player/MobileRemoteDock";
import { hasActivePlayback } from "@/modules/sniff/helpers";
import { SniffWorkspace } from "@/modules/sniff/SniffWorkspace";

export function RemoteApp() {
  const { themeMode, setTheme } = useRemoteTheme();
  const { toast, showToast } = useRemoteToast();
  const gateway = useRemoteGateway(showToast);

  const [devicesOpen, setDevicesOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [capsOpen, setCapsOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [remoteOverlayOpen, setRemoteOverlayOpen] = useState(false);
  const [hasCastOnce, setHasCastOnce] = useState(false);

  const handleCastSuccess = useCallback(
    (nextStatus: PlaybackStatus) => {
      gateway.applyPlaybackStatus(nextStatus);
      setHasCastOnce(true);
      setRemoteOverlayOpen(true);
      void gateway.loadHistory();
    },
    [gateway]
  );

  const handleRequireDevice = useCallback(() => {
    showToast("请先选择一台投屏设备", true);
    setDevicesOpen(true);
  }, [showToast]);

  const showMobileDock = hasActivePlayback(gateway.status) || hasCastOnce;

  return (
    <div className="min-h-dvh bg-background text-foreground">
      <div
        className={cn(
          "mx-auto flex w-full max-w-5xl flex-col gap-3.5 px-3 py-3 sm:px-5 sm:py-5",
          showMobileDock && !remoteOverlayOpen && "pb-20 lg:pb-5"
        )}
      >
        <RemoteHeader
          selectedDevice={gateway.selectedDevice}
          connected={gateway.devicesConnected}
          wsConnected={gateway.wsConnected}
          authStatus={gateway.authStatus}
          themeMode={themeMode}
          onChangeTheme={setTheme}
          onOpenDevices={() => setDevicesOpen(true)}
          onOpenHistory={() => setHistoryOpen(true)}
          onOpenSettings={() => setSettingsOpen(true)}
        />

        <main className="grid grid-cols-1 items-start gap-4 lg:grid-cols-12">
          <div className="min-w-0 lg:col-span-7">
            <SniffWorkspace
              job={gateway.activeJob}
              submitting={gateway.submittingJob}
              authStatus={gateway.authStatus}
              authBusy={gateway.authBusy}
              status={gateway.status}
              hasSelectedDevice={Boolean(gateway.selectedDevice)}
              onStartSniff={gateway.startSniff}
              onCancelSniff={gateway.cancelSniff}
              onOpenAuth={gateway.openAuthWindow}
              onCompleteAuth={gateway.completeAuth}
              onRequireDevice={handleRequireDevice}
              onCastSuccess={handleCastSuccess}
              onOpenRemote={() => setRemoteOverlayOpen(true)}
              onToast={showToast}
            />
          </div>

          <aside className="hidden min-w-0 lg:col-span-5 lg:flex lg:flex-col lg:gap-4">
            <CompactRemoteCard
              status={gateway.status}
              selectedDevice={gateway.selectedDevice}
              wsConnected={gateway.wsConnected}
              onStatusUpdated={gateway.applyPlaybackStatus}
              onToast={showToast}
            />

            <Card>
              <CardHeader>
                <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
                  <History className="size-4 text-muted-foreground" />
                  <span>最近播放</span>
                </div>
                <div className="flex items-center gap-1">
                  {gateway.history.length > 5 ? (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      className="h-7 px-2 text-xs text-muted-foreground"
                      onClick={() => setHistoryOpen(true)}
                    >
                      全部 ({gateway.history.length})
                    </Button>
                  ) : null}
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    className="size-7"
                    onClick={() => void gateway.loadHistory()}
                    disabled={gateway.refreshingHistory}
                    aria-label="刷新播放历史"
                    title="刷新播放历史"
                  >
                    <RefreshCw
                      className={cn(
                        "size-3.5",
                        gateway.refreshingHistory && "animate-spin"
                      )}
                    />
                  </Button>
                </div>
              </CardHeader>
              <CardContent>
                <HistoryList
                  items={gateway.history}
                  maxItems={5}
                  onRefresh={() => void gateway.loadHistory()}
                  onResumed={handleCastSuccess}
                  onToast={showToast}
                />
              </CardContent>
            </Card>
          </aside>
        </main>
      </div>

      <MobileRemoteDock
        visible={showMobileDock}
        expanded={remoteOverlayOpen}
        status={gateway.status}
        selectedDevice={gateway.selectedDevice}
        wsConnected={gateway.wsConnected}
        onExpand={() => setRemoteOverlayOpen(true)}
        onCollapse={() => setRemoteOverlayOpen(false)}
        onStatusUpdated={gateway.applyPlaybackStatus}
        onToast={showToast}
      />

      <DeviceAndTestDialog
        open={devicesOpen}
        onOpenChange={setDevicesOpen}
        devices={gateway.devices}
        selectedDevice={gateway.selectedDevice}
        connected={gateway.devicesConnected}
        onDevicesUpdated={gateway.updateDevicesState}
        onStatusUpdated={gateway.applyPlaybackStatus}
        onCastSuccess={handleCastSuccess}
        onOpenCapabilities={() => setCapsOpen(true)}
        onToast={showToast}
      />

      <HistoryDialog
        open={historyOpen}
        onOpenChange={setHistoryOpen}
        items={gateway.history}
        refreshing={gateway.refreshingHistory}
        onRefresh={() => void gateway.loadHistory()}
        onResumed={handleCastSuccess}
        onToast={showToast}
      />

      <CapabilitiesDialog open={capsOpen} onOpenChange={setCapsOpen} />

      <GatewaySettingsDialog
        open={settingsOpen}
        onOpenChange={setSettingsOpen}
        authStatus={gateway.authStatus}
        authBusy={gateway.authBusy}
        onRefreshAuth={gateway.refreshAuthStatus}
        onOpenAuthWindow={() => gateway.openAuthWindow()}
        onCompleteAuth={() => gateway.completeAuth()}
        onClearAuth={gateway.clearAuth}
        onSaved={() => void gateway.refreshStatus()}
        onToast={showToast}
      />

      {toast ? (
        <div
          key={toast.id}
          role="status"
          aria-live="polite"
          className={cn(
            "pointer-events-none fixed inset-x-0 z-50 flex justify-center px-4",
            showMobileDock && !remoteOverlayOpen
              ? "bottom-20 lg:bottom-5"
              : "bottom-5"
          )}
        >
          <div
            className={cn(
              "max-w-md rounded-full border px-4 py-2 text-center text-xs font-medium shadow-lg backdrop-blur-xs",
              toast.isError
                ? "border-destructive/40 bg-card text-destructive"
                : "border-border bg-card text-foreground"
            )}
          >
            {toast.message}
          </div>
        </div>
      ) : null}
    </div>
  );
}
