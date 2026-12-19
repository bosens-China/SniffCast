import type {
  CatalogCard,
  CatalogDetailResponse,
  CatalogEpisodeItem,
  CatalogMagnetItem,
} from "@sniffcast/shared";
import { AlertTriangle, ArrowLeft, Loader2, Settings2 } from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent } from "@sniffcast/ui/card";
import { DetailHeader } from "./detail/DetailHeader";
import { EpisodeSelector } from "./detail/EpisodeSelector";
import { SourceCards } from "./detail/SourceCards";

interface CatalogDetailPanelProps {
  seed: CatalogCard | null;
  loading: boolean;
  detail: CatalogDetailResponse | null;
  error: string | null;
  torrserverReady?: boolean;
  canReturnToSearch: boolean;
  onBack: () => void;
  onBackToFeed: () => void;
  onSniffOnline: (card: CatalogCard) => void;
  onPlayEpisode: (
    episode: CatalogEpisodeItem,
    seriesTitle: string,
    posterUrl: string,
    seriesKey: string
  ) => void;
  onSelectMagnet: (magnet: CatalogMagnetItem, title: string, posterUrl?: string) => void;
  onInstallTorrServer: () => void;
  onOpenSettings: () => void;
}

export function CatalogDetailPanel({
  seed,
  loading,
  detail,
  error,
  torrserverReady,
  canReturnToSearch,
  onBack,
  onBackToFeed,
  onSniffOnline,
  onPlayEpisode,
  onSelectMagnet,
  onInstallTorrServer,
  onOpenSettings,
}: CatalogDetailPanelProps) {
  const title = detail?.title || seed?.title || "影片详情";
  const posterUrl = detail?.poster_url || seed?.poster_url || "";
  const seriesKey = detail?.series_key || "";
  const onlineItems = detail?.online_items ?? [];
  const magnetLinks = detail?.magnet_links ?? [];
  const episodes = detail?.episodes ?? [];
  const seasons = detail?.seasons ?? [];
  const watchedUrls = detail?.watched_episode_urls ?? [];
  const lastWatchedUrl = detail?.last_watched_episode_url ?? "";
  const lastWatchedLabel = detail?.last_watched_episode_label ?? "";
  const errors = detail?.errors ?? {};
  const torrAvailable = torrserverReady ?? detail?.torrserver_available ?? true;
  const isSeries = episodes.length > 1;

  return (
    <section className="flex flex-col gap-3.5">
      <div className="flex items-center justify-between gap-2">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-7 px-2 text-xs"
          onClick={onBack}
        >
          <ArrowLeft className="size-3.5" />
          {canReturnToSearch ? "返回搜索结果" : "返回榜单"}
        </Button>

        {canReturnToSearch ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 px-2 text-xs text-muted-foreground"
            onClick={onBackToFeed}
          >
            回首页榜单
          </Button>
        ) : null}
      </div>

      <DetailHeader seed={seed} detail={detail} loading={loading} />

      {loading ? (
        <Card className="border-border bg-card">
          <CardContent className="flex items-center justify-center gap-2 py-8 text-xs text-muted-foreground">
            <Loader2 className="size-4 animate-spin text-foreground" />
            <span>正在匹配在线播放源、分集目录与磁力资源...</span>
          </CardContent>
        </Card>
      ) : error ? (
        <Card className="border-destructive/35 bg-destructive/5">
          <CardContent className="flex flex-col items-center gap-2 py-6 text-center">
            <AlertTriangle className="size-5 text-destructive" />
            <p className="text-xs text-destructive">{error}</p>
            <Button type="button" size="sm" variant="outline" onClick={onOpenSettings}>
              <Settings2 className="size-3.5" />
              检查站点设置
            </Button>
          </CardContent>
        </Card>
      ) : (
        <div className="flex flex-col gap-3.5">
          {isSeries ? (
            <EpisodeSelector
              key={seriesKey || title}
              episodes={episodes}
              seasons={seasons}
              watchedUrls={watchedUrls}
              lastWatchedUrl={lastWatchedUrl}
              lastWatchedLabel={lastWatchedLabel}
              onPlayEpisode={(ep) => onPlayEpisode(ep, title, posterUrl, seriesKey)}
            />
          ) : null}

          <SourceCards
            mode={isSeries ? "series" : "movie"}
            title={title}
            posterUrl={posterUrl}
            onlineItems={onlineItems}
            magnetLinks={magnetLinks}
            errors={errors}
            torrAvailable={torrAvailable}
            onSniffOnline={onSniffOnline}
            onSelectMagnet={onSelectMagnet}
            onInstallTorrServer={onInstallTorrServer}
          />
        </div>
      )}
    </section>
  );
}
