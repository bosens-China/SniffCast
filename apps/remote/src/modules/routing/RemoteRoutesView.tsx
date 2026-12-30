import { Activity, useState } from "react";
import { Navigate, useLocation } from "react-router";
import type {
  CatalogCard,
  CatalogConnectivityResponse,
  CatalogEpisodeItem,
  CatalogFeedKind,
  CatalogResolveMode,
  CatalogYouTubeItem,
  PlaybackCatalogContext,
  PlaybackStatus,
} from "@sniffcast/shared";
import { InlineCastBanner } from "@/modules/cast/InlineCastBanner";
import { YouTubeDetailPanel } from "@/modules/cast/YouTubeDetailPanel";
import type { useInlineCast } from "@/modules/cast/useInlineCast";
import { CatalogDiscoverView } from "@/modules/catalog/detail/CatalogDiscoverView";
import type { useRemoteCatalog } from "@/modules/catalog/useRemoteCatalog";
import type { ResumeOnlineHistoryPayload } from "@/modules/components/HistoryList";
import { HistoryPageSection } from "@/modules/components/HistorySections";
import type { RequireDeviceFn } from "@/modules/devices/helpers";
import type { useRemoteGateway } from "@/modules/hooks/useRemoteGateway";
import type { useTorrServerGate } from "@/modules/hooks/useTorrServerGate";
import type { RemoteSection } from "@/modules/layout/types";
import { SniffWorkspace } from "@/modules/sniff/SniffWorkspace";
import { createHomeRoute, type RemoteRoute, type SearchSourceTab } from "./routes";

const KNOWN_PATHS = new Set(["/", "/index.html", "/search", "/detail", "/sniff", "/history"]);

type CatalogController = ReturnType<typeof useRemoteCatalog>;
type GatewayController = ReturnType<typeof useRemoteGateway>;
type InlineCastController = ReturnType<typeof useInlineCast>;
type TorrGateController = ReturnType<typeof useTorrServerGate>;
type HomeRoute = Extract<RemoteRoute, { name: "home" }>;
type SearchRoute = Extract<RemoteRoute, { name: "search" }>;

interface RemoteRoutesViewProps {
  route: RemoteRoute;
  activeSection: RemoteSection;
  canGoBack: boolean;
  backLabel: string;
  showDetailHomeShortcut: boolean;
  catalog: CatalogController;
  connectivityReport?: CatalogConnectivityResponse | null;
  gateway: GatewayController;
  inlineCast: InlineCastController;
  torrGate: TorrGateController;
  playingEpisodeUrl: string | null;
  preferredTitle: string;
  preferredPoster: string;
  onSelectFeed: (feed: CatalogFeedKind) => void;
  onGoToFeedPage: (page: number) => void;
  onSelectSearchTab: (tab: SearchSourceTab) => void;
  onOpenDetail: (card: CatalogCard, mode?: CatalogResolveMode) => void;
  onBack: (fallback: RemoteRoute) => void;
  onBackToFeed: () => void;
  onOpenHistory: () => void;
  onOpenCatalogContext: (ctx: PlaybackCatalogContext) => void;
  onResumeOnlineHistory: (payload: ResumeOnlineHistoryPayload) => void;
  onCastSuccess: (status: PlaybackStatus) => void;
  onDetailMagnetCastSuccess: (status: PlaybackStatus) => void;
  onCastOnline: (card: CatalogCard) => void;
  onOpenYouTubeOptions: (item: CatalogYouTubeItem) => void;
  onPlayEpisode: (
    episode: CatalogEpisodeItem,
    seriesTitle: string,
    posterUrl: string,
    seriesKey: string,
    episodes: CatalogEpisodeItem[]
  ) => void;
  onOpenInlineSniff: () => void;
  onCompleteInlineAuth: () => Promise<void>;
  onStartDirectSniff: (url: string, forceBrowser?: boolean) => Promise<unknown>;
  onClearJob: () => void;
  onFocusCommandInput: () => void;
  onRequireDevice: RequireDeviceFn;
  onOpenRemote: () => void;
  onOpenSettings: () => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function RemoteRoutesView({
  route,
  activeSection,
  canGoBack,
  backLabel,
  showDetailHomeShortcut,
  catalog,
  connectivityReport,
  gateway,
  inlineCast,
  torrGate,
  playingEpisodeUrl,
  preferredTitle,
  preferredPoster,
  onSelectFeed,
  onGoToFeedPage,
  onSelectSearchTab,
  onOpenDetail,
  onBack,
  onBackToFeed,
  onOpenHistory,
  onOpenCatalogContext,
  onResumeOnlineHistory,
  onCastSuccess,
  onDetailMagnetCastSuccess,
  onCastOnline,
  onOpenYouTubeOptions,
  onPlayEpisode,
  onOpenInlineSniff,
  onCompleteInlineAuth,
  onStartDirectSniff,
  onClearJob,
  onFocusCommandInput,
  onRequireDevice,
  onOpenRemote,
  onOpenSettings,
  onToast,
}: RemoteRoutesViewProps) {
  const { pathname } = useLocation();
  const [lastHomeRoute, setLastHomeRoute] = useState<HomeRoute>(() =>
    route.name === "home" ? route : createHomeRoute(catalog.activeFeed, 1)
  );
  const [lastSearchRoute, setLastSearchRoute] = useState<SearchRoute | null>(() =>
    route.name === "search" ? route : null
  );

  if (
    route.name === "home" &&
    (lastHomeRoute.feed !== route.feed || lastHomeRoute.page !== route.page)
  ) {
    setLastHomeRoute(route);
  }
  if (
    route.name === "search" &&
    (!lastSearchRoute ||
      lastSearchRoute.query !== route.query ||
      lastSearchRoute.tab !== route.tab)
  ) {
    setLastSearchRoute(route);
  }

  const sharedDiscoverProps = {
    catalog,
    history: gateway.history,
    refreshingHistory: gateway.refreshingHistory,
    connectivityReport,
    torrserverReady: torrGate.ready,
    hasSelectedDevice: Boolean(gateway.selectedDevice),
    playingEpisodeUrl,
    castingTargetKey: inlineCast.activeTargetKey,
    backLabel,
    showDetailHomeShortcut,
    onSelectFeed,
    onGoToFeedPage,
    onSelectSearchTab,
    onOpenDetail,
    onBack: () => onBack(createHomeRoute(catalog.activeFeed, 1)),
    onBackToFeed,
    onRefreshHistory: () => void gateway.loadHistory(),
    onOpenAllHistory: onOpenHistory,
    onOpenCatalogContext,
    onResumeOnlineHistory,
    onResumed: onCastSuccess,
    onDetailMagnetCastSuccess,
    onCastOnline,
    onOpenYouTubeOptions,
    onPlayEpisode,
    onRequireTorrServer: torrGate.ensureReady,
    onRequireDevice,
    onInstallTorrServer: torrGate.openManualInstall,
    onOpenSettings,
    onToast,
  };

  if (!KNOWN_PATHS.has(pathname)) {
    return <Navigate to="/" replace />;
  }

  return (
    <>
      {activeSection !== "sniff" ? (
        <InlineCastBanner
          task={inlineCast.task}
          authStatus={gateway.authStatus}
          authBusy={gateway.authBusy}
          onCancel={inlineCast.cancelTask}
          onDismiss={inlineCast.dismissTask}
          onRetry={inlineCast.retryTask}
          onOpenSniffWorkspace={onOpenInlineSniff}
          onOpenAuth={gateway.openAuthWindow}
          onCompleteAuthAndRetry={onCompleteInlineAuth}
        />
      ) : null}

      <Activity mode={route.name === "home" ? "visible" : "hidden"}>
        <CatalogDiscoverView route={lastHomeRoute} {...sharedDiscoverProps} />
      </Activity>

      {lastSearchRoute ? (
        <Activity mode={route.name === "search" ? "visible" : "hidden"}>
          <CatalogDiscoverView route={lastSearchRoute} {...sharedDiscoverProps} />
        </Activity>
      ) : null}

      <Activity mode={route.name === "history" ? "visible" : "hidden"}>
        <HistoryPageSection
          items={gateway.history}
          refreshing={gateway.refreshingHistory}
          hasSelectedDevice={Boolean(gateway.selectedDevice)}
          onRequireDevice={onRequireDevice}
          onRefresh={() => void gateway.loadHistory()}
          onOpenCatalogContext={onOpenCatalogContext}
          onResumeOnline={onResumeOnlineHistory}
          onResumed={onCastSuccess}
          onToast={onToast}
        />
      </Activity>

      {route.name === "detail" ? (
        <CatalogDiscoverView
          key={`${route.mode ?? "aggregate"}|${route.detailUrl || route.title || "detail"}`}
          route={route}
          {...sharedDiscoverProps}
        />
      ) : null}

      {route.name === "youtube" ? (
        <YouTubeDetailPanel
          key={route.url}
          route={route}
          status={gateway.status}
          hasSelectedDevice={Boolean(gateway.selectedDevice)}
          authBusy={gateway.authBusy}
          backLabel={backLabel}
          showHomeShortcut={showDetailHomeShortcut}
          onBack={() => onBack(createHomeRoute(catalog.activeFeed, 1))}
          onBackToFeed={onBackToFeed}
          onOpenAuth={gateway.openAuthWindow}
          onRequireDevice={onRequireDevice}
          onCastSuccess={onCastSuccess}
          onOpenRemote={onOpenRemote}
          onToast={onToast}
        />
      ) : null}

      {route.name === "sniff" ? (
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
          canGoBack={canGoBack}
          backLabel={backLabel}
          onBack={() => onBack(createHomeRoute(catalog.activeFeed, 1))}
          onStartSniff={onStartDirectSniff}
          onCancelSniff={gateway.cancelSniff}
          onClearJob={onClearJob}
          onFocusCommandInput={onFocusCommandInput}
          onRequireTorrServer={torrGate.ensureReady}
          onOpenAuth={gateway.openAuthWindow}
          onCompleteAuth={gateway.completeAuth}
          onRequireDevice={onRequireDevice}
          onCastSuccess={onCastSuccess}
          onOpenRemote={onOpenRemote}
          onToast={onToast}
        />
      ) : null}
    </>
  );
}
