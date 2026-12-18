import { useCallback, useEffect, useRef, useState } from "react";
import type { CatalogCard, CatalogMagnetItem, PlaybackStatus, PowerStatus } from "@sniffcast/shared";
import { cn } from "@sniffcast/ui/utils";
import { CatalogDetailPanel } from "@/modules/catalog/CatalogDetailPanel";
import { CatalogPosterWall } from "@/modules/catalog/CatalogPosterWall";
import { CatalogSearchResults } from "@/modules/catalog/CatalogSearchResults";
import { useRemoteCatalog } from "@/modules/catalog/useRemoteCatalog";
import { ContinueWatchingSection, HistoryPageSection } from "@/modules/components/HistorySections";
import { RemoteToast } from "@/modules/components/RemoteToast";
import { CapabilitiesDialog } from "@/modules/dialogs/CapabilitiesDialog";
import { DeviceManagementSheet } from "@/modules/dialogs/DeviceManagementSheet";
import { GatewaySettingsDialog } from "@/modules/dialogs/GatewaySettingsDialog";
import { TorrServerInstallDialog } from "@/modules/dialogs/TorrServerInstallDialog";
import { useRemoteGateway } from "@/modules/hooks/useRemoteGateway";
import { useRemoteTheme } from "@/modules/hooks/useRemoteTheme";
import { useRemoteToast } from "@/modules/hooks/useRemoteToast";
import { useTorrServerGate } from "@/modules/hooks/useTorrServerGate";
import { DesktopSidebar } from "@/modules/layout/DesktopSidebar";
import { MobileBottomNav } from "@/modules/layout/MobileBottomNav";
import { TopCommandBar } from "@/modules/layout/TopCommandBar";
import type { RemoteSection } from "@/modules/layout/types";
import { PwaStatusBar } from "@/modules/player/PwaStatusBar";
import { formatCountdown } from "@/modules/power/helpers";
import { HostPowerDialog } from "@/modules/power/HostPowerDialog";
import { PowerCountdownBanner } from "@/modules/power/PowerCountdownBanner";
import { useHostPower } from "@/modules/power/useHostPower";
import { RemotePlaybackLayer } from "@/modules/pwa/RemotePlaybackLayer";
import { useRemotePwa } from "@/modules/pwa/useRemotePwa";
import { hasActivePlayback, isSniffJobActive } from "@/modules/sniff/helpers";
import { SniffWorkspace } from "@/modules/sniff/SniffWorkspace";

export function RemoteApp() {
  const { themeMode, setTheme } = useRemoteTheme();
  const { toast, showToast } = useRemoteToast();
  const powerStateHandlerRef = useRef<(next: PowerStatus) => void>(() => {});
  const handleWsPowerState = useCallback((next: PowerStatus) => {
    powerStateHandlerRef.current(next);
  }, []);
  const gateway = useRemoteGateway(showToast, handleWsPowerState);
  const power = useHostPower(gateway.wsConnected, showToast);
  useEffect(() => {
    powerStateHandlerRef.current = power.applyPowerStatus;
  }, [power.applyPowerStatus]);
  const catalog = useRemoteCatalog(showToast, gateway.wsConnected);

  const [activeSection, setActiveSection] = useState<RemoteSection>("discover");
  const [devicesOpen, setDevicesOpen] = useState(false);
  const [capsOpen, setCapsOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const commandInputRef = useRef<HTMLInputElement | null>(null);
  const [remoteOverlayOpen, setRemoteOverlayOpen] = useState(false);
  const [hasCastOnce, setHasCastOnce] = useState(false);
  const [preferredTitle, setPreferredTitle] = useState("");
  const [preferredPoster, setPreferredPoster] = useState("");

  const torrGate = useTorrServerGate({
    status: gateway.torrserverStatus,
    fallbackAvailable: catalog.torrserverAvailable,
    refreshStatus: gateway.refreshTorrServerStatus,
    showToast,
  });

  const handleCastSuccess = useCallback((nextStatus: PlaybackStatus) => {
    gateway.applyPlaybackStatus(nextStatus);
    setHasCastOnce(true);
    setRemoteOverlayOpen(true);
    void gateway.loadHistory();
  }, [gateway]);

  const handleRequireDevice = useCallback(() => {
    showToast("请先选择一台投屏设备", true);
    setDevicesOpen(true);
  }, [showToast]);

  const handleSniffOnline = useCallback((card: CatalogCard) => {
    setPreferredTitle(card.title);
    setPreferredPoster(card.poster_url || "");
    setActiveSection("sniff");
    void gateway.startSniff(card.detail_url);
  }, [gateway]);

  const { ensureReady: ensureTorrServer } = torrGate;
  const handleSelectMagnet = useCallback(
    (magnet: CatalogMagnetItem, title: string, posterUrl?: string) => {
      const label = title || magnet.display_name;
      ensureTorrServer(label, () => {
        setPreferredTitle(label);
        setPreferredPoster(posterUrl || "");
        setActiveSection("sniff");
        void gateway.startSniff(magnet.uri);
      });
    },
    [ensureTorrServer, gateway]
  );

  const handleStartDirectSniff = useCallback((url: string, forceBrowser?: boolean) => {
    if (!forceBrowser) {
      setPreferredTitle("");
      setPreferredPoster("");
    }
    setActiveSection("sniff");
    return gateway.startSniff(url, forceBrowser);
  }, [gateway]);

  const handleClearJob = useCallback(() => {
    setPreferredTitle("");
    setPreferredPoster("");
    gateway.clearActiveJob();
  }, [gateway]);

  const handleSelectSection = useCallback((section: RemoteSection) => {
    if (section === "discover" && activeSection === "discover") catalog.backToFeed();
    setActiveSection(section);
  }, [activeSection, catalog]);

  const handleFocusCommandInput = useCallback(() => {
    commandInputRef.current?.focus();
    commandInputRef.current?.select();
  }, []);

  const handleSettingsSaved = useCallback(() => {
    void gateway.refreshStatus();
    catalog.refreshAfterConfigSave();
  }, [gateway, catalog]);

  const openDevices = useCallback(() => setDevicesOpen(true), []);
  const openSettings = useCallback(() => setSettingsOpen(true), []);
  const openRemoteMini = useCallback(() => setRemoteOverlayOpen(true), []);
  const closeRemoteMini = useCallback(() => setRemoteOverlayOpen(false), []);
  const handleRetryConnection = useCallback(() => {
    gateway.reconnectNow();
  }, [gateway]);

  const { pwa, wakeLock, focusModeOpen, enterFocusMode, exitFocusMode } = useRemotePwa({
    onSelectSection: setActiveSection,
    onStartSniff: handleStartDirectSniff,
    onSearchCatalog: catalog.searchCatalog,
    onCloseMiniOverlay: closeRemoteMini,
  });

  const activePlayback = hasActivePlayback(gateway.status);
  const showMobileDock = (activePlayback || hasCastOnce) && !focusModeOpen;
  const showFocusRemote =
    activePlayback || hasCastOnce || Boolean(gateway.selectedDevice && gateway.devicesConnected);
  const sniffActive = gateway.submittingJob || isSniffJobActive(gateway.activeJob?.status);
  const powerBadgeText = power.pending ? formatCountdown(power.remainingSeconds) : undefined;

  const sharedNavProps = {
    activeSection,
    onSelectSection: handleSelectSection,
    wsConnected: gateway.wsConnected,
    sniffActive,
    historyCount: gateway.history.length,
    selectedDevice: gateway.selectedDevice,
    devicesConnected: gateway.devicesConnected,
    authStatus: gateway.authStatus,
    themeMode,
    onChangeTheme: setTheme,
    onDevicesUpdated: gateway.updateDevicesState,
    onStatusUpdated: gateway.applyPlaybackStatus,
    onOpenDeviceDrawer: openDevices,
    onOpenSettings: openSettings,
    onOpenPower: power.openDialog,
    showFocusRemote,
    onOpenFocusMode: enterFocusMode,
    pwa,
    wakeLock,
    onToast: showToast,
  };

  const discoverContent =
    catalog.view === "detail" ? (
      <CatalogDetailPanel
        key={catalog.detailSeed?.id ?? "detail"}
        seed={catalog.detailSeed}
        loading={catalog.detailLoading}
        detail={catalog.detailResult}
        error={catalog.detailError}
        torrserverReady={torrGate.ready}
        canReturnToSearch={catalog.previousView === "search"}
        onBack={catalog.backFromDetail}
        onBackToFeed={catalog.backToFeed}
        onSniffOnline={handleSniffOnline}
        onSelectMagnet={handleSelectMagnet}
        onInstallTorrServer={torrGate.openManualInstall}
        onOpenSettings={openSettings}
      />
    ) : catalog.view === "search" ? (
      <CatalogSearchResults
        query={catalog.searchQuery}
        loading={catalog.searchLoading}
        result={catalog.searchResult}
        error={catalog.searchError}
        torrserverReady={torrGate.ready}
        onBackToFeed={catalog.backToFeed}
        onSelectItem={(card) => void catalog.openItem(card)}
        onQuickPlayOnline={handleSniffOnline}
        onOpenSettings={openSettings}
      />
    ) : (
      <div className="flex flex-col gap-5">
        <CatalogPosterWall
          activeFeed={catalog.activeFeed}
          items={catalog.activeBucket.items}
          page={catalog.activeBucket.page}
          totalPages={catalog.activeBucket.totalPages}
          hasMore={catalog.activeBucket.hasMore}
          loading={catalog.activeBucket.loading}
          error={catalog.activeBucket.error}
          onSelectFeed={catalog.selectFeed}
          onRefresh={catalog.refreshActiveFeed}
          onGoToPage={catalog.goToFeedPage}
          onSelectItem={(card) => void catalog.openItem(card)}
          onOpenSettings={openSettings}
        />
        {gateway.history.length > 0 ? (
          <ContinueWatchingSection
            items={gateway.history}
            refreshing={gateway.refreshingHistory}
            onRefresh={() => void gateway.loadHistory()}
            onOpenAll={() => setActiveSection("history")}
            onResumed={handleCastSuccess}
            onToast={showToast}
          />
        ) : null}
      </div>
    );

  return (
    <div className="flex min-h-dvh bg-background text-foreground">
      <DesktopSidebar {...sharedNavProps} powerBadgeText={powerBadgeText} />

      <div className="flex min-w-0 flex-1 flex-col">
        <TopCommandBar
          {...sharedNavProps}
          submitting={gateway.submittingJob}
          searching={catalog.searchLoading}
          powerPending={Boolean(power.pending)}
          onSearchCatalog={catalog.searchCatalog}
          onStartSniff={handleStartDirectSniff}
          inputRef={commandInputRef}
        />

        <main
          className={cn(
            "min-w-0 flex-1 px-3 py-4 sm:px-5 lg:px-6 lg:py-5",
            showMobileDock && !remoteOverlayOpen
              ? "pb-[calc(9.5rem+env(safe-area-inset-bottom))] md:pb-24"
              : "pb-[calc(5.5rem+env(safe-area-inset-bottom))] md:pb-8"
          )}
        >
          <PwaStatusBar
            wsConnected={gateway.wsConnected}
            updateAvailable={pwa.updateAvailable}
            onApplyUpdate={pwa.applyUpdate}
            onDismissUpdate={pwa.dismissUpdate}
            onRetryConnection={handleRetryConnection}
          />
          <PowerCountdownBanner
            pending={power.pending}
            remainingSeconds={power.remainingSeconds}
            executedNotice={power.executedNotice}
            busy={power.busy}
            onCancel={power.cancelPower}
            onOpenDialog={power.openDialog}
            onDismissNotice={power.dismissExecutedNotice}
          />
          {activeSection === "discover" ? (
            discoverContent
          ) : activeSection === "sniff" ? (
            <SniffWorkspace
              job={gateway.activeJob}
              submitting={gateway.submittingJob}
              authStatus={gateway.authStatus}
              authBusy={gateway.authBusy}
              status={gateway.status}
              hasSelectedDevice={Boolean(gateway.selectedDevice)}
              torrserverReady={torrGate.ready}
              preferredTitle={preferredTitle}
              preferredPoster={preferredPoster}
              onStartSniff={handleStartDirectSniff}
              onCancelSniff={gateway.cancelSniff}
              onClearJob={handleClearJob}
              onFocusCommandInput={handleFocusCommandInput}
              onRequireTorrServer={ensureTorrServer}
              onOpenAuth={gateway.openAuthWindow}
              onCompleteAuth={gateway.completeAuth}
              onRequireDevice={handleRequireDevice}
              onCastSuccess={handleCastSuccess}
              onOpenRemote={openRemoteMini}
              onToast={showToast}
            />
          ) : (
            <HistoryPageSection
              items={gateway.history}
              refreshing={gateway.refreshingHistory}
              onRefresh={() => void gateway.loadHistory()}
              onResumed={handleCastSuccess}
              onToast={showToast}
            />
          )}
        </main>
      </div>

      <MobileBottomNav
        activeSection={activeSection}
        onSelectSection={handleSelectSection}
        sniffActive={sniffActive}
        historyCount={gateway.history.length}
      />

      <RemotePlaybackLayer
        showDock={showMobileDock}
        miniExpanded={remoteOverlayOpen}
        focusModeOpen={focusModeOpen}
        status={gateway.status}
        selectedDevice={gateway.selectedDevice}
        wsConnected={gateway.wsConnected}
        wakeLock={wakeLock}
        powerPending={power.pending}
        powerRemainingSeconds={power.remainingSeconds}
        onExpandMini={openRemoteMini}
        onCollapseMini={closeRemoteMini}
        onEnterFocusMode={enterFocusMode}
        onExitFocusMode={exitFocusMode}
        onOpenPower={power.openDialog}
        onOpenDevices={openDevices}
        onRetryConnection={handleRetryConnection}
        onStatusUpdated={gateway.applyPlaybackStatus}
        onToast={showToast}
      />

      <DeviceManagementSheet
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

      <CapabilitiesDialog open={capsOpen} onOpenChange={setCapsOpen} />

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
        onOpenChange={setSettingsOpen}
        authStatus={gateway.authStatus}
        authBusy={gateway.authBusy}
        onRefreshAuth={gateway.refreshAuthStatus}
        onOpenAuthWindow={() => gateway.openAuthWindow()}
        onCompleteAuth={() => gateway.completeAuth()}
        onClearAuth={gateway.clearAuth}
        onSaved={handleSettingsSaved}
        onToast={showToast}
      />

      <TorrServerInstallDialog
        open={torrGate.open}
        onOpenChange={torrGate.handleOpenChange}
        status={gateway.torrserverStatus}
        pendingLabel={torrGate.pendingLabel}
        onStatusChange={gateway.setTorrserverStatus}
        onReady={torrGate.handleReady}
        onToast={showToast}
      />

      <RemoteToast toast={toast} raised={showMobileDock && !remoteOverlayOpen} />
    </div>
  );
}
