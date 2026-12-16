import { useState } from "react";
import {
  formatDuration,
  type HistoryItem,
  type PlaybackStatus,
} from "@sniffcast/shared";
import { Film, Globe, Loader2, Magnet, Play, Trash2, Youtube } from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { cn } from "@sniffcast/ui/utils";
import { remoteApi } from "@/modules/hooks/client";
import {
  computeHistoryProgressPct,
  formatHistorySourceLabel,
  resolveHistoryPosterSrc,
} from "./historyHelpers";

export type HistoryLayoutMode = "grid" | "row" | "strip" | "showcase";

interface HistoryListProps {
  items: HistoryItem[];
  onRefresh: () => void;
  onResumed: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
  maxItems?: number;
  layout?: HistoryLayoutMode;
}

function SourceFallbackIcon({
  sourceType,
  className,
}: {
  sourceType?: string;
  className?: string;
}) {
  const normalized = (sourceType || "").toLowerCase();
  if (normalized === "youtube") {
    return <Youtube className={className} />;
  }
  if (normalized === "magnet") {
    return <Magnet className={className} />;
  }
  if (normalized === "proxy" || normalized.startsWith("sniff_")) {
    return <Globe className={className} />;
  }
  return <Film className={className} />;
}

function HistoryCover({
  item,
  compact = false,
}: {
  item: HistoryItem;
  compact?: boolean;
}) {
  const posterSrc = resolveHistoryPosterSrc(item.poster_url);
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const showImage = Boolean(posterSrc && failedSrc !== posterSrc);
  const progressPct = computeHistoryProgressPct(item.position, item.duration);
  const sourceLabel = formatHistorySourceLabel(item.source_type);

  return (
    <div
      className={cn(
        "relative overflow-hidden bg-muted",
        compact
          ? "aspect-video w-24 shrink-0 rounded-lg border border-border/60"
          : "aspect-video w-full border-b border-border/60"
      )}
    >
      {showImage && posterSrc ? (
        <img
          src={posterSrc}
          alt={item.title || "播放封面"}
          loading="lazy"
          onError={() => setFailedSrc(posterSrc)}
          className="h-full w-full object-cover transition-transform duration-200 group-hover:scale-[1.03]"
        />
      ) : (
        <div className="flex h-full w-full flex-col items-center justify-center gap-1 px-2 text-muted-foreground/65">
          <SourceFallbackIcon
            sourceType={item.source_type}
            className={compact ? "size-4" : "size-5"}
          />
          {!compact ? (
            <span className="text-[10px] font-medium">{sourceLabel}</span>
          ) : null}
        </div>
      )}

      {!compact ? (
        <span className="absolute top-1.5 left-1.5 rounded-md bg-black/75 px-1.5 py-0.5 text-[10px] font-medium text-white backdrop-blur-xs">
          {sourceLabel}
        </span>
      ) : null}

      {!compact && item.duration > 0 ? (
        <span className="absolute right-1.5 bottom-1.5 rounded bg-black/75 px-1.5 py-0.5 text-[10px] font-medium text-white tabular-nums">
          {formatDuration(item.position)} / {formatDuration(item.duration)}
        </span>
      ) : null}

      {progressPct > 0 ? (
        <div className="absolute inset-x-0 bottom-0 h-1 bg-black/45">
          <div
            className="h-full bg-white/90"
            style={{ width: `${progressPct}%` }}
          />
        </div>
      ) : null}
    </div>
  );
}

export function HistoryList({
  items,
  onRefresh,
  onResumed,
  onToast,
  maxItems,
  layout = "grid",
}: HistoryListProps) {
  const [busyId, setBusyId] = useState<string | null>(null);
  const visibleItems =
    maxItems && maxItems > 0 ? items.slice(0, maxItems) : items;

  const handleResume = async (item: HistoryItem) => {
    setBusyId(item.id);
    try {
      const status = await remoteApi.castDirect({
        url: item.url,
        title: item.title,
        subtitle_url: item.subtitle_url ?? null,
        poster_url: item.poster_url ?? null,
        source_type: item.source_type || "direct",
        start_position: item.position || 0,
      });
      onResumed(status);
      onToast(`正在续播：${item.title || item.url}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setBusyId(null);
    }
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

  if (layout === "row") {
    return (
      <div className="flex flex-col gap-2">
        {visibleItems.map((item) => {
          const isBusy = busyId === item.id;
          const label = item.title || item.url;
          return (
            <div
              key={item.id}
              className="group flex items-center gap-2.5 rounded-xl border border-border bg-muted/35 p-2 transition-colors hover:border-foreground/25"
            >
              <button
                type="button"
                disabled={isBusy}
                onClick={() => void handleResume(item)}
                className="flex min-w-0 flex-1 cursor-pointer items-center gap-2.5 text-left focus-visible:outline-none"
                title={`续播：${label}`}
              >
                <HistoryCover item={item} compact />
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="line-clamp-2 text-xs font-medium leading-snug text-foreground group-hover:text-primary">
                    {label}
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-muted-foreground tabular-nums">
                    <span>
                      {formatDuration(item.position)}
                      {item.duration > 0 ? ` / ${formatDuration(item.duration)}` : ""}
                    </span>
                    <Badge variant="secondary" className="px-1 py-0 text-[10px]">
                      {formatHistorySourceLabel(item.source_type)}
                    </Badge>
                  </div>
                </div>
              </button>

              <div className="flex shrink-0 items-center gap-1">
                <Button
                  type="button"
                  size="icon-sm"
                  className="size-7"
                  aria-label="续播"
                  title="续播"
                  disabled={isBusy}
                  onClick={() => void handleResume(item)}
                >
                  {isBusy ? (
                    <Loader2 className="size-3 animate-spin" />
                  ) : (
                    <Play className="size-3 fill-current" />
                  )}
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  className="size-7 text-muted-foreground hover:bg-destructive/15 hover:text-destructive"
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

  if (layout === "showcase") {
    return (
      <div className="flex snap-x snap-mandatory gap-2 overflow-x-auto pb-1 md:grid md:grid-cols-2 md:overflow-visible md:pb-0 xl:grid-cols-4">
        {visibleItems.map((item) => {
          const isBusy = busyId === item.id;
          const label = item.title || item.url;
          return (
            <button
              key={item.id}
              type="button"
              disabled={isBusy}
              onClick={() => void handleResume(item)}
              title={`续播：${label}`}
              className="group flex w-[238px] shrink-0 snap-start cursor-pointer items-center gap-2.5 rounded-xl border border-border bg-card p-2 text-left shadow-2xs transition-colors hover:border-foreground/25 md:w-auto md:shrink focus-visible:outline-none"
            >
              <HistoryCover item={item} compact />
              <div className="min-w-0 flex-1 space-y-0.5">
                <p className="truncate text-xs font-medium text-foreground group-hover:text-primary">
                  {label}
                </p>
                <p className="truncate text-[10px] text-muted-foreground tabular-nums">
                  {item.position > 0
                    ? `看到 ${formatDuration(item.position)}${item.duration > 0 ? ` / ${formatDuration(item.duration)}` : ""}`
                    : "点击继续投屏"}
                </p>
                <p className="truncate text-[10px] text-muted-foreground/80">
                  {formatHistorySourceLabel(item.source_type)}
                </p>
              </div>
              <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-muted text-foreground transition-colors group-hover:bg-primary group-hover:text-primary-foreground">
                {isBusy ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Play className="size-3.5 fill-current" />
                )}
              </span>
            </button>
          );
        })}
      </div>
    );
  }

  return (
    <div
      className={cn(
        layout === "strip"
          ? "flex snap-x snap-mandatory gap-2.5 overflow-x-auto pb-1"
          : "grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 2xl:grid-cols-5"
      )}
    >
      {visibleItems.map((item) => {
        const isBusy = busyId === item.id;
        const label = item.title || item.url;
        return (
          <div
            key={item.id}
            className={cn(
              "group relative flex flex-col overflow-hidden rounded-xl border border-border bg-card shadow-2xs transition-colors hover:border-foreground/25",
              layout === "strip" && "w-[172px] shrink-0 snap-start"
            )}
          >
            <button
              type="button"
              disabled={isBusy}
              onClick={() => void handleResume(item)}
              className="flex flex-1 cursor-pointer flex-col text-left focus-visible:outline-none"
              title={`续播：${label}`}
            >
              <HistoryCover item={item} />
              <div className="flex flex-1 flex-col justify-between gap-1 p-2.5">
                <p
                  className={cn(
                    "text-xs font-medium leading-snug text-foreground group-hover:text-primary",
                    layout === "strip" ? "line-clamp-1" : "line-clamp-2"
                  )}
                >
                  {label}
                </p>
                <p className="text-[11px] text-muted-foreground tabular-nums">
                  {item.position > 0
                    ? `上次看到 ${formatDuration(item.position)}${item.duration > 0 ? ` / ${formatDuration(item.duration)}` : ""}`
                    : "点击继续投屏"}
                </p>
              </div>
            </button>

            <div className="flex items-center justify-between gap-1 border-t border-border/60 bg-muted/25 px-2.5 py-1.5">
              <Button
                type="button"
                size="sm"
                className="h-6.5 px-2 text-[11px]"
                disabled={isBusy}
                onClick={() => void handleResume(item)}
              >
                {isBusy ? (
                  <Loader2 className="size-3 animate-spin" />
                ) : (
                  <Play className="size-3 fill-current" />
                )}
                续播
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                className="size-6.5 text-muted-foreground hover:bg-destructive/15 hover:text-destructive"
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
