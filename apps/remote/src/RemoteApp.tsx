import { useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import type {
  CatalogCard, CatalogEpisodeItem, CatalogFeedKind, CatalogYouTubeItem, PlaybackStatus, PowerStatus,
} from "@sniffcast/shared";
import { cn } from "@sniffcast/ui/utils";
import { useInlineCast } from "@/modules/cast/useInlineCast";
import { useRemoteCatalog } from "@/modules/catalog/useRemoteCatalog";
import type { ResumeOnlineHistoryPayload } from "@/modules/components/HistoryList";
import { buildHistoryOnlineCard } from "@/modules/components/historyHelpers";
import { RemoteToast } from "@/modules/components/RemoteToast";
import { SourceConnectivityBanner } from "@/modules/connectivity/SourceConnectivityBanner";
import { useSourceConnectivity } from "@/modules/connectivity/useSourceConnectivity";
import { RemoteDialogsHost } from "@/modules/dialogs/RemoteDialogsHost";
import { PendingCastBar } from "@/modules/devices/PendingCastBar";
import { useDeviceGate } from "@/modules/devices/useDeviceGate";
import { remoteApi } from "@/modules/hooks/client";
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
import { PowerCountdownBanner } from "@/modules/power/PowerCountdownBanner";
import { useHostPower } from "@/modules/power/useHostPower";
import { RemotePlaybackLayer } from "@/modules/pwa/RemotePlaybackLayer";
import { useRemotePwa } from "@/modules/pwa/useRemotePwa";
import { RemoteRoutesView } from "@/modules/routing/RemoteRoutesView";
import { getRouteSection, youtubeItemToDetailRoute, type SearchSourceTab } from "@/modules/routing/routes";
import { usePlaybackRouteSync } from "@/modules/routing/usePlaybackRouteSync";
import { useRemoteRouter } from "@/modules/routing/useRemoteRouter";
import { useSearchHistory } from "@/modules/search/useSearchHistory";
import { hasActivePlayback } from "@/modules/sniff/helpers";
import { useViewport } from "@/modules/viewport/useViewport";

export function RemoteApp() {
  const viewport = useViewport();
  const { themeMode, setTheme } = useRemoteTheme();
  const { toast, showToast } = useRemoteToast();
  const powerStateHandlerRef = useRef<(next: PowerStatus) => void>(() => {});
  const handleWsPowerState = useCallback((next: PowerStatus) => powerStateHandlerRef.current(next), []);
  const gateway = useRemoteGateway(showToast, handleWsPowerState);
  const connectivity = useSourceConnectivity();
  const power = useHostPower(gateway.wsConnected, showToast);
  useEffect(() => { powerStateHandlerRef.current = power.applyPowerStatus; }, [power.applyPowerStatus]);

  const router = useRemoteRouter();
  const { route, navigate, goBack, openSection, openFeed, openSearch, openDetail, openCatalogContext } = router;
  const activeSection = getRouteSection(route);
  const searchHistory = useSearchHistory(gateway.wsConnected, showToast);
  const catalog = useRemoteCatalog(route, showToast, gateway.wsConnected, searchHistory.refresh);
  const playbackSync = usePlaybackRouteSync({
    route, pathname: router.pathname, search: router.search, status: gateway.status, openCatalogContext,
  });

  const [capsOpen, setCapsOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const deviceGate = useDeviceGate({
    selectedDevice: gateway.selectedDevice, devicesConnected: gateway.devicesConnected,
    devicesLoaded: gateway.devicesLoaded, onDevicesUpdated: gateway.updateDevicesState, showToast,
  });
  const [mobileSearchOpen, setMobileSearchOpen] = useState(false);
  const [prevRouteName, setPrevRouteName] = useState(route.name);
  if (route.name !== prevRouteName) {
    setPrevRouteName(route.name);
    if (mobileSearchOpen) setMobileSearchOpen(false);
  }
  const commandInputRef = useRef<HTMLInputElement | null>(null);
  const [remoteOverlayOpen, setRemoteOverlayOpen] = useState(false);
  const [hasCastOnce, setHasCastOnce] = useState(false);
  const [preferredTitle, setPreferredTitle] = useState("");
  const [preferredPoster, setPreferredPoster] = useState("");

  const torrGate = useTorrServerGate({
    status: gateway.torrserverStatus, fallbackAvailable: catalog.torrserverAvailable,
    refreshStatus: gateway.refreshTorrServerStatus, showToast,
  });

  const handleCastSuccess = useCallback((nextStatus: PlaybackStatus, expand = true) => {
    gateway.applyPlaybackStatus(nextStatus);
    setHasCastOnce(true);
    if (expand && !viewport.isDesktop) setRemoteOverlayOpen(true);
    void gateway.loadHistory();
  }, [gateway, viewport.isDesktop]);

  const inlineCast = useInlineCast({
    activeJob: gateway.activeJob, hasSelectedDevice: Boolean(gateway.selectedDevice),
    startSniff: gateway.startSniff, cancelSniff: gateway.cancelSniff,
    onRequireDevice: deviceGate.requireDevice, onCastSuccess: handleCastSuccess, onToast: showToast,
  });

  const { dismissIfStale } = inlineCast;
  const routeKey = `${router.pathname}${router.search}`;
  const prevRouteKeyRef = useRef(routeKey);
  useEffect(() => {
    if (prevRouteKeyRef.current !== routeKey) {
      prevRouteKeyRef.current = routeKey;
      dismissIfStale();
    }
  }, [routeKey, dismissIfStale]);

  const { markEpisodeWatched, detailResult } = catalog;
  const { syncEpisodePlaybackContext, syncCardPlaybackContext } = playbackSync;
  const handlePlayEpisode = useCallback(
    (
      ep: CatalogEpisodeItem, seriesTitle: string, posterUrl: string,
      seriesKey: string, episodes: CatalogEpisodeItem[]
    ) => {
      const detailRoute = route.name === "detail" ? route : null;
      inlineCast.castEpisode(ep, seriesTitle, posterUrl, (nextStatus) => {
        if (seriesKey) void markEpisodeWatched(seriesKey, ep.url, ep.label);
        syncEpisodePlaybackContext({
          status: nextStatus, detailRoute, detail: detailResult,
          episode: ep, episodes, seriesTitle, posterUrl, seriesKey,
        });
      });
    },
    [detailResult, inlineCast, markEpisodeWatched, route, syncEpisodePlaybackContext]
  );

  const handleCastOnlineCard = useCallback((card: CatalogCard) => {
    const detailRoute = route.name === "detail" ? route : null;
    inlineCast.castOnlineCard(card, (nextStatus) => {
      syncCardPlaybackContext({ status: nextStatus, card, detailRoute, detail: detailResult });
    });
  }, [detailResult, inlineCast, route, syncCardPlaybackContext]);

  const handleDetailMagnetCastSuccess = useCallback((nextStatus: PlaybackStatus) => {
    handleCastSuccess(nextStatus);
    syncCardPlaybackContext({ status: nextStatus, detailRoute: route.name === "detail" ? route : null, detail: detailResult });
  }, [detailResult, handleCastSuccess, route, syncCardPlaybackContext]);

  const handleResumeOnlineHistory = useCallback((payload: ResumeOnlineHistoryPayload) => {
    inlineCast.castOnlineCard(buildHistoryOnlineCard(payload), (nextStatus) => {
      const ctx = payload.catalogContext;
      if (!ctx) return;
      const mediaUrl = nextStatus.media?.url || payload.url;
      if (!ctx.episode_url && (ctx.total_episodes ?? 0) <= 1) {
        void remoteApi.setCatalogPlaybackContext({ ...ctx, media_url: mediaUrl }).catch(() => {});
        return;
      }
      void (async () => {
        let episodes: CatalogEpisodeItem[] = [];
        try {
          const detail = await remoteApi.resolveCatalogItem({
            title: ctx.title, source: ctx.source, detail_url: ctx.detail_url,
            year: ctx.year, rating: ctx.rating, poster_url: ctx.poster_url,
          });
          episodes = detail.episodes ?? [];
        } catch { /* fallback to original ctx */ }
        const idx = ctx.episode_url ? episodes.findIndex((ep) => ep.url === ctx.episode_url) : -1;
        await remoteApi.setCatalogPlaybackContext({
          ...ctx, media_url: mediaUrl,
          ...(episodes.length > 0 ? { episodes } : {}),
          ...(idx >= 0 ? { episode_index: idx } : {}),
        }).catch(() => {});
      })();
    }, payload.startPosition);
  }, [inlineCast]);

  const handleOpenYouTubeDetail = useCallback((item: CatalogYouTubeItem) => {
    navigate(youtubeItemToDetailRoute(item));
  }, [navigate]);

  const handleStartDirectSniff = useCallback((url: string, forceBrowser?: boolean) => {
    inlineCast.dismissTask();
    if (!forceBrowser) { setPreferredTitle(""); setPreferredPoster(""); }
    navigate({ name: "sniff" });
    return gateway.startSniff(url, forceBrowser);
  }, [gateway, inlineCast, navigate]);

  const handleClearJob = useCallback(() => {
    setPreferredTitle("");
    setPreferredPoster("");
    gateway.clearActiveJob();
  }, [gateway]);

  const handleSelectSection = useCallback(
    (section: RemoteSection) => openSection(section, catalog.activeFeed),
    [catalog.activeFeed, openSection]
  );
  const handleSearchNavigate = useCallback((rawQuery: string) => {
    dismissIfStale();
    if (!openSearch(rawQuery, "all")) showToast("请输入影片名称或粘贴视频链接", true);
  }, [dismissIfStale, openSearch, showToast]);
  const handleSelectFeed = useCallback((feed: CatalogFeedKind) => openFeed(feed, 1), [openFeed]);
  const handleGoToFeedPage = useCallback((page: number) => openFeed(catalog.activeFeed, page), [catalog.activeFeed, openFeed]);
  const handleSelectSearchTab = useCallback((tab: SearchSourceTab) => {
    if (route.name === "search") openSearch(route.query, tab, { replace: true, preserveScroll: true });
  }, [openSearch, route]);
  const handleBackToFeed = useCallback(() => openFeed(catalog.activeFeed, 1), [catalog.activeFeed, openFeed]);
  const handleOpenInlineSniff = useCallback(() => {
    if (inlineCast.task) { setPreferredTitle(inlineCast.task.label); setPreferredPoster(inlineCast.task.posterUrl || ""); }
    inlineCast.dismissTask();
    navigate({ name: "sniff" });
  }, [inlineCast, navigate]);
  const handleCompleteInlineAuth = useCallback(async () => {
    await gateway.completeAuth();
    await inlineCast.retryTask();
  }, [gateway, inlineCast]);
  const handleFocusCommandInput = useCallback(() => {
    if (viewport.isMobile) flushSync(() => setMobileSearchOpen(true));
    const input = commandInputRef.current;
    if (!input) return;
    input.focus({ preventScroll: true });
    if (input.value) input.select();
  }, [viewport.isMobile]);
  const handleSettingsSaved = useCallback(() => {
    void gateway.refreshStatus();
    catalog.refreshAfterConfigSave();
    void connectivity.recheck();
  }, [gateway, catalog, connectivity]);
  const openSettings = useCallback(() => setSettingsOpen(true), []);
  const openRemoteMini = useCallback(() => setRemoteOverlayOpen(true), []);
  const closeRemoteMini = useCallback(() => setRemoteOverlayOpen(false), []);
  const handleRetryConnection = useCallback(() => gateway.reconnectNow(), [gateway]);

  const { pwa, wakeLock, focusModeOpen, enterFocusMode, exitFocusMode } = useRemotePwa({
    onSelectSection: handleSelectSection,
    onStartSniff: handleStartDirectSniff,
    onSearchCatalog: handleSearchNavigate,
    onCloseMiniOverlay: closeRemoteMini,
  });

  const activePlayback = hasActivePlayback(gateway.status);
  const showDock = (activePlayback || hasCastOnce) && !focusModeOpen;
  const mainBottomPad = viewport.isDesktop
    ? showDock ? "pb-28" : "pb-8"
    : viewport.isTablet
      ? showDock ? "pb-24" : "pb-8"
      : showDock && !remoteOverlayOpen
        ? "pb-[calc(9.5rem+env(safe-area-inset-bottom))]"
        : "pb-[calc(5.5rem+env(safe-area-inset-bottom))]";
  const showFocusRemote =
    activePlayback || hasCastOnce || Boolean(gateway.selectedDevice && gateway.devicesConnected);

  const powerBadgeText = power.pending ? formatCountdown(power.remainingSeconds) : undefined;
  const syncedQuery = route.name === "search" ? route.query : "";
  const showDetailHomeShortcut = (route.name === "detail" || route.name === "youtube") && router.previousRoute?.name !== "home";
  const handleOpenActiveDetail = playbackSync.activeContext
    ? () => { if (playbackSync.activeContext) openCatalogContext(playbackSync.activeContext); }
    : undefined;

  const sharedNavProps = {
    activeSection,
    onSelectSection: handleSelectSection,
    wsConnected: gateway.wsConnected,
    historyCount: gateway.history.length,
    selectedDevice: gateway.selectedDevice,
    devicesConnected: gateway.devicesConnected,
    scanningDevices: deviceGate.autoScanning,
    authStatus: gateway.authStatus,
    themeMode,
    onChangeTheme: setTheme,
    onOpenDeviceDrawer: deviceGate.openDevices,
    onOpenSettings: openSettings,
    onOpenPower: power.openDialog,
    pwa,
    onToast: showToast,
  };

  return (
    <div className="flex min-h-dvh bg-background text-foreground">
      {viewport.isDesktop ? (
        <DesktopSidebar {...sharedNavProps} powerBadgeText={powerBadgeText} />
      ) : null}

      <div className="flex min-w-0 flex-1 flex-col">
        <TopCommandBar
          {...sharedNavProps}
          onRequireDevice={deviceGate.requireDevice}
          onCastSuccess={handleCastSuccess}
          routeName={route.name}
          showFocusRemote={showFocusRemote}
          onOpenFocusMode={enterFocusMode}
          wakeLock={wakeLock}
          submitting={gateway.submittingJob}
          searching={catalog.searchLoading}
          powerPending={Boolean(power.pending)}
          syncedQuery={syncedQuery}
          searchHistory={searchHistory.items}
          onRemoveSearchHistory={(q) => void searchHistory.removeItem(q)}
          onClearSearchHistory={() => void searchHistory.clearAll()}
          onSearchCatalog={handleSearchNavigate}
          onStartSniff={handleStartDirectSniff}
          inputRef={commandInputRef}
          mobileSearchOpen={mobileSearchOpen}
          onMobileSearchOpenChange={setMobileSearchOpen}
        />

        <main className={cn("min-w-0 flex-1 px-3 py-4 sm:px-5 lg:px-6 lg:py-5", mainBottomPad)}>
          <div className="mx-auto w-full max-w-[1440px]">
          <PwaStatusBar
            wsConnected={gateway.wsConnected}
            updateAvailable={pwa.updateAvailable}
            onApplyUpdate={pwa.applyUpdate}
            onDismissUpdate={pwa.dismissUpdate}
            onRetryConnection={handleRetryConnection}
          />
          <SourceConnectivityBanner
            unreachable={connectivity.unreachable} checking={connectivity.checking} dismissed={connectivity.dismissed}
            onRecheck={() => void connectivity.recheck()} onOpenSettings={openSettings} onDismiss={connectivity.dismiss}
          />
          <PowerCountdownBanner
            pending={power.pending} remainingSeconds={power.remainingSeconds}
            executedNotice={power.executedNotice} busy={power.busy}
            onCancel={power.cancelPower} onOpenDialog={power.openDialog}
            onDismissNotice={power.dismissExecutedNotice}
          />
          {deviceGate.pendingCast?.phase === "scanning" ? (
            <PendingCastBar label={deviceGate.pendingCast.label} phase="scanning" onCancel={deviceGate.cancelPendingCast} />
          ) : null}
          <RemoteRoutesView
            route={route}
            activeSection={activeSection}
            canGoBack={router.canGoBack}
            backLabel={router.backLabel}
            showDetailHomeShortcut={showDetailHomeShortcut}
            catalog={catalog} connectivityReport={connectivity.report}
            gateway={gateway}
            inlineCast={inlineCast}
            torrGate={torrGate}
            playingEpisodeUrl={playbackSync.playingEpisodeUrl}
            preferredTitle={preferredTitle}
            preferredPoster={preferredPoster}
            onSelectFeed={handleSelectFeed}
            onGoToFeedPage={handleGoToFeedPage}
            onSelectSearchTab={handleSelectSearchTab}
            onOpenDetail={openDetail}
            onBack={goBack}
            onBackToFeed={handleBackToFeed}
            onOpenHistory={() => navigate({ name: "history" })}
            onOpenCatalogContext={openCatalogContext}
            onResumeOnlineHistory={handleResumeOnlineHistory}
            onCastSuccess={handleCastSuccess}
            onDetailMagnetCastSuccess={handleDetailMagnetCastSuccess}
            onCastOnline={handleCastOnlineCard}
            onOpenYouTubeOptions={handleOpenYouTubeDetail}
            onPlayEpisode={handlePlayEpisode}
            onOpenInlineSniff={handleOpenInlineSniff}
            onCompleteInlineAuth={handleCompleteInlineAuth}
            onStartDirectSniff={handleStartDirectSniff}
            onClearJob={handleClearJob}
            onFocusCommandInput={handleFocusCommandInput}
            onRequireDevice={deviceGate.requireDevice}
            onOpenRemote={openRemoteMini}
            onOpenSettings={openSettings}
            onToast={showToast}
          />
          </div>
        </main>
      </div>

      {viewport.isMobile ? (
        <MobileBottomNav activeSection={activeSection} onSelectSection={handleSelectSection} historyCount={gateway.history.length} />
      ) : null}

      <RemotePlaybackLayer
        isDesktop={viewport.isDesktop} showDock={showDock}
        miniExpanded={remoteOverlayOpen} focusModeOpen={focusModeOpen}
        status={gateway.status} selectedDevice={gateway.selectedDevice}
        wsConnected={gateway.wsConnected} wakeLock={wakeLock}
        powerPending={power.pending} powerRemainingSeconds={power.remainingSeconds}
        onExpandMini={openRemoteMini} onCollapseMini={closeRemoteMini}
        onEnterFocusMode={enterFocusMode} onExitFocusMode={exitFocusMode}
        onOpenPower={power.openDialog} onOpenDevices={deviceGate.openDevices}
        onOpenActiveDetail={handleOpenActiveDetail} onRetryConnection={handleRetryConnection}
        onStatusUpdated={gateway.applyPlaybackStatus} onToast={showToast}
      />

      <RemoteDialogsHost
        gateway={gateway} power={power} torrGate={torrGate}
        devicesOpen={deviceGate.devicesOpen} onDevicesOpenChange={deviceGate.handleDevicesOpenChange}
        pendingCastLabel={deviceGate.pendingCast?.phase === "selecting" ? deviceGate.pendingCast.label : undefined}
        onCancelPendingCast={deviceGate.cancelPendingCast} onDeviceReady={deviceGate.handleDeviceReady}
        capsOpen={capsOpen} onCapsOpenChange={setCapsOpen}
        settingsOpen={settingsOpen} onSettingsOpenChange={setSettingsOpen}
        onCastSuccess={handleCastSuccess} onSettingsSaved={handleSettingsSaved}
        connectivity={connectivity} onToast={showToast}
      />
      <RemoteToast toast={toast} raised={showDock && (viewport.isDesktop || !remoteOverlayOpen)} />
    </div>
  );
}
