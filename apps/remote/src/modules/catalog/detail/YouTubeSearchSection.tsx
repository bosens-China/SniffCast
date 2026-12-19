import { useMemo, useState } from "react";
import type { CatalogYouTubeItem } from "@sniffcast/shared";
import { ListVideo, Play, Youtube } from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Card, CardContent } from "@sniffcast/ui/card";
import { cn } from "@sniffcast/ui/utils";

const LONG_VIDEO_MIN_SECONDS = 1200;

interface YouTubeSearchSectionProps {
  items: CatalogYouTubeItem[];
  error?: string;
  onQuickPlayYouTube: (item: CatalogYouTubeItem) => void;
}

function formatYouTubeDuration(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  if (safe <= 0) return "";
  const hours = Math.floor(safe / 3600);
  const mins = Math.floor((safe % 3600) / 60);
  const secs = safe % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  if (hours > 0) {
    return `${hours}:${pad(mins)}:${pad(secs)}`;
  }
  return `${mins}:${pad(secs)}`;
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
  error,
  onQuickPlayYouTube,
}: YouTubeSearchSectionProps) {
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
    <Card className="border-border bg-card">
      <CardContent className="space-y-3 p-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
            <Youtube className="size-4 text-muted-foreground" />
            <span>YouTube 视频</span>
            <Badge variant="outline" className="px-1.5 py-0 text-[10px] tabular-nums">
              {items.length}
            </Badge>
          </div>

          {items.length > 0 ? (
            <div className="inline-flex items-center gap-1 rounded-lg border border-border bg-muted/50 p-0.5">
              <button
                type="button"
                onClick={() => setOnlyLong(false)}
                className={cn(
                  "cursor-pointer rounded-md px-2 py-0.5 text-[11px] font-medium transition-colors",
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
                  "cursor-pointer rounded-md px-2 py-0.5 text-[11px] font-medium tabular-nums transition-colors",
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
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {visibleItems.map((item) => {
              const duration = formatYouTubeDuration(item.duration_sec);
              const views = formatViewCount(item.view_count);
              return (
                <button
                  key={item.id || item.url}
                  type="button"
                  onClick={() => onQuickPlayYouTube(item)}
                  className="group flex min-w-0 cursor-pointer flex-col gap-2 rounded-xl border border-border/70 bg-muted/25 p-2 text-left transition-colors hover:border-border hover:bg-muted/50"
                >
                  <div className="relative aspect-video w-full overflow-hidden rounded-lg bg-muted">
                    <YouTubeThumb src={item.thumbnail_url} title={item.title} />
                    {item.is_playlist ? (
                      <span className="absolute top-1.5 left-1.5 inline-flex items-center gap-1 rounded-md bg-black/80 px-1.5 py-0.5 text-[10px] font-medium text-white backdrop-blur-xs">
                        <ListVideo className="size-3" />
                        {item.playlist_count > 0
                          ? `合集 · ${item.playlist_count}`
                          : "合集"}
                      </span>
                    ) : null}
                    {duration ? (
                      <span className="absolute right-1.5 bottom-1.5 rounded-md bg-black/80 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-white tabular-nums">
                        {duration}
                      </span>
                    ) : null}
                  </div>

                  <div className="min-w-0 space-y-1 px-0.5">
                    <p className="line-clamp-2 text-xs leading-snug font-medium text-foreground group-hover:text-primary">
                      {item.title}
                    </p>
                    <p className="truncate text-[11px] text-muted-foreground">
                      {[item.channel, views].filter(Boolean).join(" · ") || "点击解析投屏"}
                    </p>
                  </div>
                </button>
              );
            })}
          </div>
        ) : (
          <p className="py-2 text-xs text-muted-foreground">
            {onlyLong && items.length > 0
              ? "当前结果中没有 20 分钟以上的长视频，可切换回「全部」查看。"
              : error || "暂未在 YouTube 找到相关视频。"}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
