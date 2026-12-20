import { useMemo, useState } from "react";
import type { CatalogYouTubeItem } from "@sniffcast/shared";
import {
  Cast,
  ChevronDown,
  ListVideo,
  Loader2,
  Play,
  SlidersHorizontal,
  Youtube,
} from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent } from "@sniffcast/ui/card";
import { cn } from "@sniffcast/ui/utils";
import { useViewport } from "@/modules/viewport/useViewport";

const LONG_VIDEO_MIN_SECONDS = 1200;

interface YouTubeSearchSectionProps {
  items: CatalogYouTubeItem[];
  hasMore?: boolean;
  loadingMore?: boolean;
  error?: string;
  castingTargetKey?: string | null;
  onCastYouTube: (item: CatalogYouTubeItem) => void;
  onOpenYouTubeOptions: (item: CatalogYouTubeItem) => void;
  onLoadMore?: () => void;
}

function formatYouTubeDuration(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  if (safe <= 0) return "";
  const hours = Math.floor(safe / 3600);
  const mins = Math.floor((safe % 3600) / 60);
  const secs = safe % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  return hours > 0 ? `${hours}:${pad(mins)}:${pad(secs)}` : `${mins}:${pad(secs)}`;
}

function formatViewCount(count: number): string {
  if (!Number.isFinite(count) || count <= 0) return "";
  if (count >= 100_000_000) {
    return `${(count / 100_000_000).toFixed(1).replace(/\.0$/, "")}亿次观看`;
  }
  if (count >= 10_000) {
    return `${(count / 10_000).toFixed(1).replace(/\.0$/, "")}万次观看`;
  }
  return `${Math.floor(count)}次观看`;
}

function YouTubeThumb({ src, title }: { src: string; title: string }) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  if (!src || failedSrc === src) {
    return (
      <div className="flex h-full w-full items-center justify-center bg-muted text-muted-foreground/60">
        <Play className="size-7" />
      </div>
    );
  }
  return (
    <img
      src={src}
      alt={title}
      loading="lazy"
      onError={() => setFailedSrc(src)}
      className="h-full w-full object-cover transition-transform duration-200 group-hover:scale-[1.03]"
    />
  );
}

export function YouTubeSearchSection({
  items,
  hasMore = false,
  loadingMore = false,
  error,
  castingTargetKey,
  onCastYouTube,
  onOpenYouTubeOptions,
  onLoadMore,
}: YouTubeSearchSectionProps) {
  const { isDesktop } = useViewport();
  const isTouch = !isDesktop;
  const [onlyLong, setOnlyLong] = useState(false);

  const longCount = useMemo(
    () => items.filter((item) => item.duration_sec >= LONG_VIDEO_MIN_SECONDS).length,
    [items]
  );

  const visibleItems = useMemo(
    () =>
      onlyLong
        ? items.filter((item) => item.duration_sec >= LONG_VIDEO_MIN_SECONDS)
        : items,
    [items, onlyLong]
  );

  return (
    <Card className="border-0 bg-transparent shadow-none sm:border sm:border-border sm:bg-card">
      <CardContent className="space-y-3 p-0 sm:p-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
            <Youtube className="size-4 text-muted-foreground" />
            <span>YouTube 视频</span>
            <Badge variant="outline" className="px-1.5 py-0 text-[10px] tabular-nums">
              {items.length}
              {hasMore ? "+" : ""}
            </Badge>
          </div>

          {items.length > 0 ? (
            <div className="inline-flex items-center gap-1 rounded-lg border border-border bg-muted/50 p-1 lg:p-0.5">
              <button
                type="button"
                onClick={() => setOnlyLong(false)}
                className={cn(
                  "cursor-pointer rounded-md font-medium transition-colors",
                  isTouch ? "min-h-9 px-3 py-1 text-xs" : "min-h-7 px-2 py-0.5 text-[11px]",
                  !onlyLong
                    ? "bg-card text-foreground shadow-2xs"
                    : "text-muted-foreground hover:text-foreground"
                )}
              >
                全部
              </button>
              <button
                type="button"
                onClick={() => setOnlyLong(true)}
                className={cn(
                  "cursor-pointer rounded-md font-medium tabular-nums transition-colors",
                  isTouch ? "min-h-9 px-3 py-1 text-xs" : "min-h-7 px-2 py-0.5 text-[11px]",
                  onlyLong
                    ? "bg-card text-foreground shadow-2xs"
                    : "text-muted-foreground hover:text-foreground"
                )}
              >
                长视频 (≥20分钟){longCount > 0 ? ` · ${longCount}` : ""}
              </button>
            </div>
          ) : null}
        </div>

        {visibleItems.length > 0 ? (
          <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2 lg:grid-cols-3">
            {visibleItems.map((item) => {
              const itemKey = item.id || item.url;
              const isCasting = castingTargetKey === itemKey;
              const duration = formatYouTubeDuration(item.duration_sec);
              const views = formatViewCount(item.view_count);
              const iconBtnClass = cn("rounded-full", isTouch ? "size-8" : "size-7");
              return (
                <div
                  key={itemKey}
                  className={cn(
                    "group flex h-full min-w-0 items-center gap-3 rounded-xl border bg-muted/25 p-2.5 transition-colors",
                    isCasting
                      ? "border-foreground/40 bg-muted/55"
                      : "border-border/70 hover:border-border hover:bg-muted/45"
                  )}
                >
                  <button
                    type="button"
                    disabled={isCasting}
                    onClick={() => onCastYouTube(item)}
                    className="flex min-w-0 flex-1 cursor-pointer items-center gap-3 text-left disabled:cursor-wait"
                  >
                    <div className="relative aspect-video w-32 shrink-0 overflow-hidden rounded-lg border border-border/60 bg-muted sm:w-36">
                      <YouTubeThumb src={item.thumbnail_url} title={item.title} />
                      {item.is_playlist ? (
                        <span className="absolute top-1 left-1 inline-flex items-center gap-0.5 rounded bg-black/80 px-1 py-0.5 text-[9px] leading-none font-medium text-white backdrop-blur-xs">
                          <ListVideo className="size-2.5" />
                          {item.playlist_count > 0 ? item.playlist_count : "合集"}
                        </span>
                      ) : null}
                      {duration ? (
                        <span className="absolute right-1 bottom-1 rounded bg-black/80 px-1 py-0.5 font-mono text-[9px] leading-none font-medium text-white tabular-nums">
                          {duration}
                        </span>
                      ) : null}
                      {isCasting ? (
                        <span className="absolute inset-0 flex items-center justify-center bg-black/60 text-white backdrop-blur-xs">
                          <Loader2 className="size-4 animate-spin" />
                        </span>
                      ) : null}
                    </div>

                    <div className="flex min-h-[68px] min-w-0 flex-1 flex-col justify-center gap-0.5 sm:min-h-[76px]">
                      <p className="line-clamp-2 text-xs leading-snug font-medium text-foreground group-hover:text-primary">
                        {item.title}
                      </p>
                      <p className="truncate text-[11px] text-muted-foreground">
                        {[item.channel, views].filter(Boolean).join(" · ") || "点击直接投屏"}
                      </p>
                    </div>
                  </button>

                  <div className="flex shrink-0 items-center gap-0.5">
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-sm"
                      className={cn(
                        iconBtnClass,
                        "text-muted-foreground hover:text-foreground"
                      )}
                      onClick={() => onOpenYouTubeOptions(item)}
                      title="画质与跳过恰饭选项"
                      aria-label={`设置 ${item.title} 的投屏画质`}
                    >
                      <SlidersHorizontal className="size-3.5" />
                    </Button>
                    <Button
                      type="button"
                      size="icon-sm"
                      variant="secondary"
                      className={cn(iconBtnClass, "hover:bg-primary hover:text-primary-foreground")}
                      disabled={isCasting}
                      onClick={() => onCastYouTube(item)}
                      title="投屏"
                      aria-label={`投屏 ${item.title}`}
                    >
                      {isCasting ? (
                        <Loader2 className="size-3.5 animate-spin" />
                      ) : (
                        <Cast className="size-3.5" />
                      )}
                    </Button>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="py-2 text-xs text-muted-foreground">
            {onlyLong && items.length > 0
              ? "当前已加载结果中没有 20 分钟以上的长视频，可点击下方「加载更多」或切回「全部」。"
              : error || "暂未在 YouTube 找到相关视频。"}
          </p>
        )}

        {hasMore && onLoadMore ? (
          <div className="flex justify-center pt-1">
            <Button
              type="button"
              variant="outline"
              size="sm"
              className={cn("gap-1.5 px-4 text-xs", isTouch ? "h-9" : "h-8")}
              disabled={loadingMore}
              onClick={onLoadMore}
            >
              {loadingMore ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <ChevronDown className="size-3.5" />
              )}
              {loadingMore ? "正在加载更多 YouTube 视频..." : "加载更多 YouTube 视频"}
            </Button>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
