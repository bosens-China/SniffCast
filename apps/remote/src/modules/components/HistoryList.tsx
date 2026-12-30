import { useState } from "react";
import {
  formatDuration,
  type HistoryItem,
  type PlaybackCatalogContext,
  type PlaybackStatus,
} from "@sniffcast/shared";
import { Film, Globe, Loader2, Magnet, Play, Trash2, Youtube } from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { cn } from "@sniffcast/ui/utils";
import type { RequireDeviceFn } from "@/modules/devices/helpers";
import { remoteApi } from "@/modules/hooks/client";
import { useViewport } from "@/modules/viewport/useViewport";
import {
  computeHistoryProgressPct,
  extractHistoryCatalogContext,
  formatHistoryProgressText,
  formatHistorySourceLabel,
  isPortraitHistoryItem,
  resolveHistoryPosterSrc,
  resolveHistoryResumePlan,
} from "./historyHelpers";

export type HistoryLayoutMode = "grid" | "row" | "showcase";

export interface ResumeOnlineHistoryPayload {
  url: string;
  title: string;
  posterUrl?: string;
  startPosition?: number;
  catalogContext?: PlaybackCatalogContext | null;
}

interface HistoryListProps {
  items: HistoryItem[];
  hasSelectedDevice?: boolean;
  onRequireDevice?: RequireDeviceFn;
  onRefresh: () => void;
  onResumed: (status: PlaybackStatus) => void;
  onOpenCatalogContext?: (ctx: PlaybackCatalogContext) => void;
  onResumeOnline?: (payload: ResumeOnlineHistoryPayload) => void;
  onToast: (message: string, isError?: boolean) => void;
  maxItems?: number;
  layout?: HistoryLayoutMode;
}

function SourceFallbackIcon({ sourceType, className }: { sourceType?: string; className?: string }) {
  const normalized = (sourceType || "").toLowerCase();
  if (normalized === "youtube") return <Youtube className={className} />;
  if (normalized === "magnet") return <Magnet className={className} />;
  if (normalized === "proxy" || normalized.startsWith("sniff_")) return <Globe className={className} />;
  return <Film className={className} />;
}

function HistoryCover({
  item,
  size = "list",
}: {
  item: HistoryItem;
  size?: "strip" | "list";
}) {
  const posterSrc = resolveHistoryPosterSrc(item.poster_url);
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const showImage = Boolean(posterSrc && failedSrc !== posterSrc);
  const portrait = showImage && isPortraitHistoryItem(item);
  const progressPct = computeHistoryProgressPct(item.position, item.duration);

  return (
    <div
      className={cn(
        "relative aspect-video shrink-0 overflow-hidden rounded-lg border border-border/60 bg-muted",
        size === "strip" ? "w-28 sm:w-32" : "w-32 sm:w-36"
      )}
    >
      {showImage && posterSrc ? (
        portrait ? (
          <>
            <img
              src={posterSrc}
              alt=""
              aria-hidden="true"
              loading="lazy"
              className="absolute inset-0 h-full w-full scale-110 object-cover opacity-35 blur-md"
            />
            <img
              src={posterSrc}
              alt={item.title || "播放封面"}
              loading="lazy"
              onError={() => setFailedSrc(posterSrc)}
              className="relative z-10 mx-auto h-full w-auto object-contain transition-transform duration-200 group-hover:scale-[1.03]"
            />
          </>
        ) : (
          <img
            src={posterSrc}
            alt={item.title || "播放封面"}
            loading="lazy"
            onError={() => setFailedSrc(posterSrc)}
            className="h-full w-full object-cover transition-transform duration-200 group-hover:scale-[1.03]"
          />
        )
      ) : (
        <div className="flex h-full w-full items-center justify-center text-muted-foreground/65">
          <SourceFallbackIcon sourceType={item.source_type} className="size-4" />
        </div>
      )}

      {size === "list" && item.duration > 0 ? (
        <span className="absolute right-1 bottom-1 z-20 rounded bg-black/80 px-1 py-0.5 font-mono text-[9px] leading-none font-medium text-white tabular-nums">
          {formatDuration(item.position)}
        </span>
      ) : null}

      {progressPct > 0 ? (
        <div className="absolute inset-x-0 bottom-0 z-20 h-0.5 bg-black/45">
          <div className="h-full bg-white/90" style={{ width: `${progressPct}%` }} />
        </div>
      ) : null}
    </div>
  );
}

export function HistoryList({
  items, hasSelectedDevice = true, onRequireDevice, onRefresh, onResumed, onOpenCatalogContext, onResumeOnline, onToast, maxItems, layout = "grid",
}: HistoryListProps) {
  const { isDesktop } = useViewport();
  const isTouch = !isDesktop;
  const [busyId, setBusyId] = useState<string | null>(null);
  const visibleItems = maxItems && maxItems > 0 ? items.slice(0, maxItems) : items;

  const handleResume = async (item: HistoryItem, skipDeviceCheck = false) => {
    const plan = resolveHistoryResumePlan(item);
    if (plan.kind === "online" && onResumeOnline) {
      onResumeOnline({
        url: plan.url,
        title: plan.title,
        posterUrl: plan.posterUrl,
        startPosition: item.position || 0,
        catalogContext: plan.catalogContext,
      });
      return;
    }

    if (!skipDeviceCheck && !hasSelectedDevice && onRequireDevice) {
      onRequireDevice(() => { void handleResume(item, true); }, item.title || item.url);
      return;
    }

    setBusyId(item.id);
    try {
      let status: PlaybackStatus;
      if (plan.kind === "local") {
        status = await remoteApi.castLocal({ ...plan.source, start_position: item.position || 0 });
      } else if (plan.kind === "youtube") {
        status = await remoteApi.castYouTube({
          url: plan.url, title: plan.title, poster_url: plan.posterUrl ?? null,
          quality: "best", sponsorblock: true, start_position: item.position || 0,
        });
      } else if (plan.kind === "magnet") {
        status = await remoteApi.castMagnet({
          magnet_uri: plan.magnetUri, title: plan.title, file_index: plan.fileIndex,
          subtitle_mode: plan.subtitleMode, poster_url: plan.posterUrl ?? null,
          start_position: item.position || 0,
        });
      } else {
        status = await remoteApi.castDirect({
          url: item.url, title: item.title, subtitle_url: item.subtitle_url ?? null,
          poster_url: item.poster_url ?? null, source_type: item.source_type || "direct",
          start_position: item.position || 0,
        });
      }
      const ctx = extractHistoryCatalogContext(item);
      if (ctx) {
        void remoteApi.setCatalogPlaybackContext({ ...ctx, media_url: status.media?.url || item.url }).catch(() => {});
      }
      onResumed(status);
      onToast(`正在续播：${item.title || item.url}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setBusyId(null);
    }
  };

  const handleCardPrimary = (item: HistoryItem) => {
    const ctx = extractHistoryCatalogContext(item);
    if (ctx && onOpenCatalogContext) {
      onOpenCatalogContext(ctx);
      return;
    }
    void handleResume(item);
  };

  const handleDelete = async (item: HistoryItem) => {
    setBusyId(item.id);
    try {
      await remoteApi.deleteHistory(item.id);
      onRefresh();
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setBusyId(null);
    }
  };

  if (visibleItems.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-border py-6 text-center text-xs text-muted-foreground">
        暂无播放记录
      </div>
    );
  }

  if (layout === "showcase") {
    return (
      <div className="flex snap-x snap-mandatory gap-2.5 overflow-x-auto pb-1 md:grid md:grid-cols-2 md:overflow-visible md:pb-0 xl:grid-cols-4">
        {visibleItems.map((item) => {
          const isBusy = busyId === item.id;
          const label = item.title || item.url;
          const ctx = extractHistoryCatalogContext(item);
          return (
            <div
              key={item.id}
              className="group flex h-full w-[272px] shrink-0 snap-start items-center gap-2 rounded-xl border border-border bg-card p-2 shadow-2xs transition-colors hover:border-foreground/25 md:w-auto md:shrink"
            >
              <button
                type="button"
                disabled={isBusy}
                onClick={() => handleCardPrimary(item)}
                title={ctx ? `进入详情：${label}` : `续播：${label}`}
                className="flex min-w-0 flex-1 cursor-pointer items-center gap-2.5 text-left focus-visible:outline-none"
              >
                <HistoryCover item={item} size="strip" />
                <div className="min-w-0 flex-1 space-y-0.5">
                  <p className="truncate text-xs font-medium text-foreground group-hover:text-primary">
                    {label}
                  </p>
                  <p className="truncate text-[10px] text-muted-foreground tabular-nums">
                    {formatHistoryProgressText(item, true)}
                  </p>
                  <p className="truncate text-[10px] text-muted-foreground/80">
                    {formatHistorySourceLabel(item.source_type)}
                  </p>
                </div>
              </button>
              <button
                type="button"
                disabled={isBusy}
                aria-label={`续播 ${label}`}
                title="一键续播"
                onClick={() => void handleResume(item)}
                className={cn(
                  "flex shrink-0 cursor-pointer items-center justify-center rounded-full bg-muted text-foreground transition-colors hover:bg-primary hover:text-primary-foreground active:scale-95",
                  isTouch ? "size-8" : "size-7"
                )}
              >
                {isBusy ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Play className="ml-0.5 size-3.5 fill-current" />
                )}
              </button>
            </div>
          );
        })}
      </div>
    );
  }

  const iconBtnClass = cn("rounded-full", isTouch ? "size-8" : "size-7");

  return (
    <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2 lg:grid-cols-3">
      {visibleItems.map((item) => {
        const isBusy = busyId === item.id;
        const label = item.title || item.url;
        const ctx = extractHistoryCatalogContext(item);
        const epLabel = ctx?.episode_label?.trim() || "";
        const sourceLabel = formatHistorySourceLabel(item.source_type);
        const metaLine = [
          sourceLabel,
          epLabel && !label.includes(epLabel) ? epLabel : "",
        ]
          .filter(Boolean)
          .join(" · ");
        return (
          <div
            key={item.id}
            className="group flex h-full min-w-0 items-center gap-3 rounded-xl border border-border bg-card p-2.5 shadow-2xs transition-colors hover:border-foreground/25"
          >
            <button
              type="button"
              disabled={isBusy}
              onClick={() => handleCardPrimary(item)}
              className="flex min-w-0 flex-1 cursor-pointer items-center gap-3 text-left focus-visible:outline-none"
              title={ctx ? `打开详情：${label}` : `续播：${label}`}
            >
              <HistoryCover item={item} size="list" />
              <div className="flex min-h-[68px] min-w-0 flex-1 flex-col justify-center gap-0.5 sm:min-h-[76px]">
                <p className="line-clamp-2 text-xs leading-snug font-medium text-foreground group-hover:text-primary">
                  {label}
                </p>
                <p className="truncate text-[11px] text-muted-foreground tabular-nums">
                  {formatHistoryProgressText(item, true)}
                </p>
                <p className="truncate text-[10px] text-muted-foreground/80">
                  {metaLine}
                </p>
              </div>
            </button>

            <div className="flex shrink-0 items-center gap-0.5">
              <Button
                type="button"
                size="icon-sm"
                variant="secondary"
                className={cn(
                  iconBtnClass,
                  "active:scale-95 hover:bg-primary hover:text-primary-foreground"
                )}
                aria-label={`续播 ${label}`}
                title="续播"
                disabled={isBusy}
                onClick={() => void handleResume(item)}
              >
                {isBusy ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Play className="ml-0.5 size-3.5 fill-current" />
                )}
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                className={cn(
                  iconBtnClass,
                  "text-muted-foreground hover:bg-destructive/15 hover:text-destructive"
                )}
                aria-label="删除记录"
                title="删除记录"
                disabled={isBusy}
                onClick={() => void handleDelete(item)}
              >
                <Trash2 className="size-3.5" />
              </Button>
            </div>
          </div>
        );
      })}
    </div>
  );
}
