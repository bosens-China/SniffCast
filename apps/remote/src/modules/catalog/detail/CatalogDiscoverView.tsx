import type {
  CatalogCard,
  CatalogEpisodeItem,
  CatalogMagnetItem,
  CatalogYouTubeItem,
  HistoryItem,
  PlaybackStatus,
} from "@sniffcast/shared";
import { ContinueWatchingSection } from "@/modules/components/HistorySections";
import { CatalogDetailPanel } from "../CatalogDetailPanel";
import { CatalogPosterWall } from "../CatalogPosterWall";
import { CatalogSearchResults } from "../CatalogSearchResults";
import type { useRemoteCatalog } from "../useRemoteCatalog";

type CatalogController = ReturnType<typeof useRemoteCatalog>;

interface CatalogDiscoverViewProps {
  catalog: CatalogController;
  history: HistoryItem[];
  refreshingHistory: boolean;
  torrserverReady: boolean;
  onRefreshHistory: () => void;
  onOpenAllHistory: () => void;
  onResumed: (status: PlaybackStatus) => void;
  onSniffOnline: (card: CatalogCard) => void;
  onQuickPlayYouTube: (item: CatalogYouTubeItem) => void;
  onPlayEpisode: (
    episode: CatalogEpisodeItem,
    seriesTitle: string,
    posterUrl: string,
    seriesKey: string
  ) => void;
  onSelectMagnet: (magnet: CatalogMagnetItem, title: string, posterUrl?: string) => void;
  onInstallTorrServer: () => void;
  onOpenSettings: () => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function CatalogDiscoverView({
  catalog,
  history,
  refreshingHistory,
  torrserverReady,
  onRefreshHistory,
  onOpenAllHistory,
  onResumed,
  onSniffOnline,
  onQuickPlayYouTube,
  onPlayEpisode,
  onSelectMagnet,
  onInstallTorrServer,
  onOpenSettings,
  onToast,
}: CatalogDiscoverViewProps) {
  if (catalog.view === "detail") {
    return (
      <CatalogDetailPanel
        key={catalog.detailSeed?.id ?? "detail"}
        seed={catalog.detailSeed}
        loading={catalog.detailLoading}
        detail={catalog.detailResult}
        error={catalog.detailError}
        torrserverReady={torrserverReady}
        canReturnToSearch={catalog.previousView === "search"}
        onBack={catalog.backFromDetail}
        onBackToFeed={catalog.backToFeed}
        onSniffOnline={onSniffOnline}
        onPlayEpisode={onPlayEpisode}
        onSelectMagnet={onSelectMagnet}
        onInstallTorrServer={onInstallTorrServer}
        onOpenSettings={onOpenSettings}
      />
    );
  }

  if (catalog.view === "search") {
    return (
      <CatalogSearchResults
        query={catalog.searchQuery}
        loading={catalog.searchLoading}
        result={catalog.searchResult}
        error={catalog.searchError}
        torrserverReady={torrserverReady}
        onBackToFeed={catalog.backToFeed}
        onSelectItem={(card) => void catalog.openItem(card)}
        onQuickPlayOnline={onSniffOnline}
        onQuickPlayYouTube={onQuickPlayYouTube}
        onOpenSettings={onOpenSettings}
      />
    );
  }

  return (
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
        onOpenSettings={onOpenSettings}
      />
      {history.length > 0 ? (
        <ContinueWatchingSection
          items={history}
          refreshing={refreshingHistory}
          onRefresh={onRefreshHistory}
          onOpenAll={onOpenAllHistory}
          onResumed={onResumed}
          onToast={onToast}
        />
      ) : null}
    </div>
  );
}
