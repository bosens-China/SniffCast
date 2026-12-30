import type {
  CatalogCard,
  CatalogConnectivityResponse,
  CatalogEpisodeItem,
  CatalogFeedKind,
  CatalogResolveMode,
  CatalogYouTubeItem,
  HistoryItem,
  PlaybackCatalogContext,
  PlaybackStatus,
} from "@sniffcast/shared";
import type { ResumeOnlineHistoryPayload } from "@/modules/components/HistoryList";
import { ContinueWatchingSection } from "@/modules/components/HistorySections";
import type { RequireDeviceFn } from "@/modules/devices/helpers";
import type { RemoteRoute, SearchSourceTab } from "@/modules/routing/routes";
import { CatalogDetailPanel } from "../CatalogDetailPanel";
import { CatalogPosterWall } from "../CatalogPosterWall";
import { CatalogSearchResults } from "../CatalogSearchResults";
import type { useRemoteCatalog } from "../useRemoteCatalog";

type CatalogController = ReturnType<typeof useRemoteCatalog>;

interface CatalogDiscoverViewProps {
  route: RemoteRoute;
  catalog: CatalogController;
  history: HistoryItem[];
  refreshingHistory: boolean;
  connectivityReport?: CatalogConnectivityResponse | null;
  torrserverReady: boolean;
  hasSelectedDevice: boolean;
  playingEpisodeUrl?: string | null;
  castingTargetKey?: string | null;
  backLabel: string;
  showDetailHomeShortcut: boolean;
  onSelectFeed: (feed: CatalogFeedKind) => void;
  onGoToFeedPage: (page: number) => void;
  onSelectSearchTab: (tab: SearchSourceTab) => void;
  onOpenDetail: (card: CatalogCard, mode?: CatalogResolveMode) => void;
  onBack: () => void;
  onBackToFeed: () => void;
  onRefreshHistory: () => void;
  onOpenAllHistory: () => void;
  onOpenCatalogContext: (ctx: PlaybackCatalogContext) => void;
  onResumeOnlineHistory: (payload: ResumeOnlineHistoryPayload) => void;
  onResumed: (status: PlaybackStatus) => void;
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
  onRequireTorrServer: (label: string, onReady: () => void) => void;
  onRequireDevice: RequireDeviceFn;
  onInstallTorrServer: () => void;
  onOpenSettings: () => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function CatalogDiscoverView({
  route,
  catalog,
  history,
  refreshingHistory,
  connectivityReport,
  torrserverReady,
  hasSelectedDevice,
  playingEpisodeUrl,
  castingTargetKey,
  backLabel,
  showDetailHomeShortcut,
  onSelectFeed,
  onGoToFeedPage,
  onSelectSearchTab,
  onOpenDetail,
  onBack,
  onBackToFeed,
  onRefreshHistory,
  onOpenAllHistory,
  onOpenCatalogContext,
  onResumeOnlineHistory,
  onResumed,
  onDetailMagnetCastSuccess,
  onCastOnline,
  onOpenYouTubeOptions,
  onPlayEpisode,
  onRequireTorrServer,
  onRequireDevice,
  onInstallTorrServer,
  onOpenSettings,
  onToast,
}: CatalogDiscoverViewProps) {
  if (route.name === "detail") {
    return (
      <CatalogDetailPanel
        key={catalog.detailSeed?.id ?? route.detailUrl ?? route.title}
        seed={catalog.detailSeed}
        resolveMode={route.mode ?? "aggregate"}
        loading={catalog.detailLoading}
        detail={catalog.detailResult}
        error={catalog.detailError}
        torrserverReady={torrserverReady}
        hasSelectedDevice={hasSelectedDevice}
        playingEpisodeUrl={playingEpisodeUrl}
        castingTargetKey={castingTargetKey}
        backLabel={backLabel}
        showHomeShortcut={showDetailHomeShortcut}
        onBack={onBack}
        onBackToFeed={onBackToFeed}
        onOpenDetail={onOpenDetail}
        onCastOnline={onCastOnline}
        onPlayEpisode={onPlayEpisode}
        onRequireTorrServer={onRequireTorrServer}
        onRequireDevice={onRequireDevice}
        onCastSuccess={onDetailMagnetCastSuccess}
        onInstallTorrServer={onInstallTorrServer}
        onOpenSettings={onOpenSettings}
        onToast={onToast}
      />
    );
  }

  if (route.name === "search") {
    return (
      <CatalogSearchResults
        query={route.query}
        selectedTab={route.tab}
        loading={catalog.searchLoading}
        result={catalog.searchResult}
        error={catalog.searchError}
        youtubeHasMore={catalog.youtubeHasMore}
        youtubeLoadingMore={catalog.youtubeLoadingMore}
        connectivityReport={connectivityReport}
        torrserverReady={torrserverReady}
        castingTargetKey={castingTargetKey}
        onSelectTab={onSelectSearchTab}
        onBackToFeed={onBackToFeed}
        onSelectItem={(card) => onOpenDetail(card, "source_only")}
        onPrefetchItem={(card) => catalog.prefetchDetail(card, "source_only")}
        onOpenYouTubeOptions={onOpenYouTubeOptions}
        onLoadMoreYouTube={() => void catalog.loadMoreYouTube()}
      />
    );
  }

  return (
    <div className="flex flex-col gap-5">
      {history.length > 0 ? (
        <ContinueWatchingSection
          items={history}
          refreshing={refreshingHistory}
          hasSelectedDevice={hasSelectedDevice}
          onRequireDevice={onRequireDevice}
          onRefresh={onRefreshHistory}
          onOpenAll={onOpenAllHistory}
          onOpenCatalogContext={onOpenCatalogContext}
          onResumeOnline={onResumeOnlineHistory}
          onResumed={onResumed}
          onToast={onToast}
        />
      ) : null}
      <CatalogPosterWall
        activeFeed={catalog.activeFeed}
        items={catalog.activeBucket.items}
        page={catalog.activeBucket.page}
        totalPages={catalog.activeBucket.totalPages}
        hasMore={catalog.activeBucket.hasMore}
        loading={catalog.activeBucket.loading}
        error={catalog.activeBucket.error}
        onSelectFeed={onSelectFeed}
        onRefresh={catalog.refreshActiveFeed}
        onGoToPage={onGoToFeedPage}
        onSelectItem={(card) => onOpenDetail(card, "aggregate")}
        onPrefetchItem={(card) => catalog.prefetchDetail(card, "aggregate")}
        onOpenSettings={onOpenSettings}
      />
    </div>
  );
}
