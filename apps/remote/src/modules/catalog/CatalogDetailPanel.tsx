import type {
  CatalogCard,
  CatalogDetailResponse,
  CatalogEpisodeItem,
  CatalogResolveMode,
  PlaybackStatus,
} from "@sniffcast/shared";
import { AlertTriangle, ArrowLeft, Loader2, Settings2 } from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent } from "@sniffcast/ui/card";
import type { RequireDeviceFn } from "@/modules/devices/helpers";
import { DetailHeader } from "./detail/DetailHeader";
import { EpisodeSelector } from "./detail/EpisodeSelector";
import { SourceCards } from "./detail/SourceCards";

interface CatalogDetailPanelProps {
  seed: CatalogCard | null;
  resolveMode?: CatalogResolveMode;
  loading: boolean;
  detail: CatalogDetailResponse | null;
  error: string | null;
  torrserverReady?: boolean;
  hasSelectedDevice: boolean;
  playingEpisodeUrl?: string | null;
  castingTargetKey?: string | null;
  backLabel: string;
  showHomeShortcut: boolean;
  onBack: () => void;
  onBackToFeed: () => void;
  onOpenDetail: (card: CatalogCard) => void;
  onCastOnline: (card: CatalogCard) => void;
  onPlayEpisode: (
    episode: CatalogEpisodeItem,
    seriesTitle: string,
    posterUrl: string,
    seriesKey: string,
    episodes: CatalogEpisodeItem[]
  ) => void;
  onRequireTorrServer: (label: string, onReady: () => void) => void;
  onRequireDevice: RequireDeviceFn;
  onCastSuccess: (status: PlaybackStatus) => void;
  onInstallTorrServer: () => void;
  onOpenSettings: () => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function CatalogDetailPanel({
  seed,
  resolveMode = "aggregate",
  loading,
  detail,
  error,
  torrserverReady,
  hasSelectedDevice,
  playingEpisodeUrl,
  castingTargetKey,
  backLabel,
  showHomeShortcut,
  onBack,
  onBackToFeed,
  onOpenDetail,
  onCastOnline,
  onPlayEpisode,
  onRequireTorrServer,
  onRequireDevice,
  onCastSuccess,
  onInstallTorrServer,
  onOpenSettings,
  onToast,
}: CatalogDetailPanelProps) {
  const title = detail?.title || seed?.title || "影片详情";
  const posterUrl = detail?.poster_url || seed?.poster_url || "";
  const seriesKey = detail?.series_key || "";
  const primarySourceUrl = seriesKey.startsWith("4kvm:")
    ? seriesKey.slice(5)
    : seed?.source === "4kvm"
      ? seed.detail_url
      : "";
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
          className="h-9 px-2.5 text-xs sm:h-8"
          onClick={onBack}
        >
          <ArrowLeft className="size-3.5" />
          {backLabel}
        </Button>

        {showHomeShortcut ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-9 px-2.5 text-xs text-muted-foreground sm:h-8"
            onClick={onBackToFeed}
          >
            回首页
          </Button>
        ) : null}
      </div>

      <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-[320px_minmax(0,1fr)] lg:items-start lg:gap-5 xl:grid-cols-[360px_minmax(0,1fr)]">
        <div className="lg:sticky lg:top-20">
          <DetailHeader seed={seed} detail={detail} loading={loading} />
        </div>

        <div className="flex min-w-0 flex-col gap-3.5">
          {loading ? (
            <Card className="border-border bg-card">
              <CardContent className="flex items-center justify-center gap-2 py-8 text-xs text-muted-foreground">
                <Loader2 className="size-4 animate-spin text-foreground" />
                <span>
                  {resolveMode === "source_only"
                    ? "正在加载片源详情..."
                    : "正在匹配在线播放源、分集目录与磁力资源..."}
                </span>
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
            <>
              {isSeries ? (
                <EpisodeSelector
                  key={seriesKey || title}
                  episodes={episodes}
                  seasons={seasons}
                  watchedUrls={watchedUrls}
                  lastWatchedUrl={lastWatchedUrl}
                  lastWatchedLabel={lastWatchedLabel}
                  playingEpisodeUrl={playingEpisodeUrl}
                  castingTargetKey={castingTargetKey}
                  onPlayEpisode={(ep) => onPlayEpisode(ep, title, posterUrl, seriesKey, episodes)}
                />
              ) : null}

              <SourceCards
                mode={isSeries ? "series" : "movie"}
                resolveMode={resolveMode}
                seedSource={seed?.source}
                title={title}
                posterUrl={posterUrl}
                primarySourceUrl={primarySourceUrl}
                onlineItems={onlineItems}
                magnetLinks={magnetLinks}
                errors={errors}
                torrAvailable={torrAvailable}
                hasSelectedDevice={hasSelectedDevice}
                castingTargetKey={castingTargetKey}
                onOpenDetail={onOpenDetail}
                onCastOnline={onCastOnline}
                onRequireTorrServer={onRequireTorrServer}
                onRequireDevice={onRequireDevice}
                onCastSuccess={onCastSuccess}
                onInstallTorrServer={onInstallTorrServer}
                onToast={onToast}
              />
            </>
          )}
        </div>
      </div>
    </section>
  );
}
