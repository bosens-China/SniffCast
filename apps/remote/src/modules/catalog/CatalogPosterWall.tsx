import { useEffect, useRef, useState } from "react";
import type { CatalogCard, CatalogFeedKind } from "@sniffcast/shared";
import {
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  Film,
  Flame,
  RefreshCw,
  Settings2,
  Star,
} from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent } from "@sniffcast/ui/card";
import { cn } from "@sniffcast/ui/utils";

interface CatalogPosterWallProps {
  activeFeed: CatalogFeedKind;
  items: CatalogCard[];
  page: number;
  totalPages: number;
  hasMore: boolean;
  loading: boolean;
  error: string | null;
  onSelectFeed: (feed: CatalogFeedKind) => void;
  onRefresh: () => void;
  onGoToPage: (page: number) => void;
  onSelectItem: (card: CatalogCard) => void;
  onOpenSettings: () => void;
}

type PageToken = number | "ellipsis-left" | "ellipsis-right";

function scrollPageToTop(): void {
  if (typeof window === "undefined") return;
  try {
    window.scrollTo({ top: 0, left: 0, behavior: "instant" as ScrollBehavior });
  } catch {
    window.scrollTo(0, 0);
  }
  if (typeof document !== "undefined") {
    document.documentElement.scrollTop = 0;
    document.body.scrollTop = 0;
  }
}

function getPaginationTokens(current: number, totalPages: number): PageToken[] {
  const total = Math.max(1, current, totalPages);
  if (total <= 7) {
    return Array.from({ length: total }, (_, idx) => idx + 1);
  }
  const tokens: PageToken[] = [1];
  const windowStart = Math.max(2, current - 1);
  const windowEnd = Math.min(total - 1, current + 1);

  if (windowStart > 2) {
    tokens.push("ellipsis-left");
  }
  for (let p = windowStart; p <= windowEnd; p += 1) {
    tokens.push(p);
  }
  if (windowEnd < total - 1) {
    tokens.push("ellipsis-right");
  }
  tokens.push(total);
  return tokens;
}

function PosterCard({
  card,
  onSelect,
}: {
  card: CatalogCard;
  onSelect: (card: CatalogCard) => void;
}) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const imgFailed = Boolean(card.poster_url && failedSrc === card.poster_url);

  return (
    <button
      type="button"
      onClick={() => onSelect(card)}
      className="group flex min-w-0 cursor-pointer flex-col gap-1.5 text-left focus-visible:outline-none"
    >
      <div className="relative aspect-[2/3] w-full overflow-hidden rounded-xl border border-border/70 bg-muted">
        {card.poster_url && !imgFailed ? (
          <img
            src={card.poster_url}
            alt={card.title}
            loading="lazy"
            onError={() => setFailedSrc(card.poster_url)}
            className="h-full w-full object-cover transition-transform duration-200 group-hover:scale-[1.03]"
          />
        ) : (
          <div className="flex h-full w-full flex-col items-center justify-center gap-1.5 p-2 text-muted-foreground/60">
            <Film className="size-6" />
            <span className="line-clamp-2 text-center text-[10px]">
              {card.title}
            </span>
          </div>
        )}

        {card.rating ? (
          <span className="absolute top-1.5 right-1.5 inline-flex items-center gap-0.5 rounded-md bg-black/75 px-1.5 py-0.5 text-[10px] font-semibold text-white backdrop-blur-xs">
            <Star className="size-2.5 fill-amber-400 text-amber-400" />
            {card.rating}
          </span>
        ) : card.badge ? (
          <span className="absolute right-1.5 bottom-1.5 max-w-[90%] truncate rounded-md bg-black/75 px-1.5 py-0.5 text-[10px] font-medium text-white backdrop-blur-xs">
            {card.badge}
          </span>
        ) : null}
      </div>

      <div className="min-w-0 px-0.5">
        <p className="truncate text-xs font-medium text-foreground group-hover:text-primary">
          {card.title}
        </p>
        <p className="truncate text-[10px] text-muted-foreground">
          {[card.year, card.source === "4kvm" ? "在线" : "豆瓣高分"]
            .filter(Boolean)
            .join(" · ")}
        </p>
      </div>
    </button>
  );
}

export function CatalogPosterWall({
  activeFeed,
  items,
  page,
  totalPages,
  hasMore,
  loading,
  error,
  onSelectFeed,
  onRefresh,
  onGoToPage,
  onSelectItem,
  onOpenSettings,
}: CatalogPosterWallProps) {
  const effectiveTotalPages = Math.max(page, totalPages, hasMore ? page + 1 : 1);
  const showPagination = effectiveTotalPages > 1;
  const canGoNext = !loading && hasMore;
  const pageTokens = getPaginationTokens(page, effectiveTotalPages);

  const lastPageKeyRef = useRef(`${activeFeed}:${page}`);
  const pendingScrollTopRef = useRef(false);

  useEffect(() => {
    const currentKey = `${activeFeed}:${page}`;
    let shouldScroll = false;
    if (currentKey !== lastPageKeyRef.current) {
      lastPageKeyRef.current = currentKey;
      shouldScroll = true;
      pendingScrollTopRef.current = loading;
    } else if (!loading && pendingScrollTopRef.current) {
      pendingScrollTopRef.current = false;
      shouldScroll = true;
    }
    if (!shouldScroll) return;
    scrollPageToTop();
    const frame = window.requestAnimationFrame(() => scrollPageToTop());
    return () => window.cancelAnimationFrame(frame);
  }, [activeFeed, page, loading]);

  const handlePageChange = (nextPage: number) => {
    if (loading || nextPage < 1 || nextPage === page) return;
    pendingScrollTopRef.current = true;
    onGoToPage(nextPage);
    scrollPageToTop();
  };

  return (
    <section className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-2">
        <div
          role="tablist"
          aria-label="影片推荐榜单"
          className="inline-flex items-center gap-1 rounded-lg border border-border bg-muted/50 p-0.5"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeFeed === "douban_top250"}
            onClick={() => onSelectFeed("douban_top250")}
            className={cn(
              "inline-flex cursor-pointer items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
              activeFeed === "douban_top250"
                ? "bg-card text-foreground shadow-2xs"
                : "text-muted-foreground hover:text-foreground"
            )}
          >
            <Star className="size-3.5" />
            豆瓣高分
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeFeed === "hot"}
            onClick={() => onSelectFeed("hot")}
            className={cn(
              "inline-flex cursor-pointer items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
              activeFeed === "hot"
                ? "bg-card text-foreground shadow-2xs"
                : "text-muted-foreground hover:text-foreground"
            )}
          >
            <Flame className="size-3.5" />
            近期热播
          </button>
        </div>

        <div className="flex items-center gap-1.5">
          {showPagination ? (
            <div className="hidden items-center gap-0.5 rounded-lg border border-border bg-muted/40 p-0.5 sm:inline-flex">
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                className="size-6"
                disabled={page <= 1 || loading}
                onClick={() => handlePageChange(page - 1)}
                aria-label="上一页"
                title="上一页"
              >
                <ChevronLeft className="size-3.5" />
              </Button>
              <span className="px-1.5 text-[11px] font-medium text-muted-foreground tabular-nums">
                {page} / {effectiveTotalPages} 页
              </span>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                className="size-6"
                disabled={!canGoNext}
                onClick={() => handlePageChange(page + 1)}
                aria-label="下一页"
                title="下一页"
              >
                <ChevronRight className="size-3.5" />
              </Button>
            </div>
          ) : null}

          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 gap-1 px-2 text-xs text-muted-foreground"
            disabled={loading}
            onClick={onRefresh}
          >
            <RefreshCw className={cn("size-3.5", loading && "animate-spin")} />
            刷新
          </Button>
        </div>
      </div>

      {error && items.length > 0 ? (
        <div className="flex items-center gap-2 rounded-xl border border-amber-500/35 bg-muted/40 px-3 py-2 text-[11px] text-muted-foreground">
          <AlertTriangle className="size-3.5 shrink-0 text-amber-500" />
          <span className="min-w-0 flex-1 truncate">{error}</span>
        </div>
      ) : null}

      {loading ? (
        <div className="grid grid-cols-3 gap-2.5 sm:grid-cols-4 sm:gap-3.5 lg:grid-cols-5 xl:grid-cols-6 2xl:grid-cols-7">
          {Array.from({ length: 14 }).map((_, idx) => (
            <div key={idx} className="flex flex-col gap-1.5">
              <div className="aspect-[2/3] w-full animate-pulse rounded-xl bg-muted" />
              <div className="h-3 w-3/4 animate-pulse rounded bg-muted" />
            </div>
          ))}
        </div>
      ) : items.length === 0 ? (
        <Card className="border-dashed border-border bg-card">
          <CardContent className="flex flex-col items-center gap-2.5 px-4 py-7 text-center">
            <AlertTriangle className="size-6 text-amber-500/80" />
            <div className="space-y-1">
              <p className="text-xs font-medium text-foreground">
                {error || "暂未获取到推荐片单"}
              </p>
              <p className="text-[11px] text-muted-foreground">
                仍可直接在上方搜索片名，或粘贴网页 / YouTube / 磁力链接投屏。
              </p>
            </div>
            <div className="flex flex-wrap items-center justify-center gap-2 pt-0.5">
              {page > 1 ? (
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  onClick={() => handlePageChange(1)}
                >
                  <ChevronLeft className="size-3.5" />
                  返回第 1 页
                </Button>
              ) : null}
              <Button type="button" size="sm" variant="secondary" onClick={onRefresh}>
                <RefreshCw className="size-3.5" />
                重试加载
              </Button>
              <Button type="button" size="sm" variant="outline" onClick={onOpenSettings}>
                <Settings2 className="size-3.5" />
                检查站点地址
              </Button>
            </div>
          </CardContent>
        </Card>
      ) : (
        <div className="grid grid-cols-3 gap-2.5 sm:grid-cols-4 sm:gap-3.5 lg:grid-cols-5 xl:grid-cols-6 2xl:grid-cols-7">
          {items.map((card) => (
            <PosterCard key={card.id} card={card} onSelect={onSelectItem} />
          ))}
        </div>
      )}

      {!loading && showPagination ? (
        <nav
          aria-label="片单分页"
          className="flex items-center justify-center gap-1.5 pt-2 pb-1"
        >
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-8 gap-1 px-2.5 text-xs"
            disabled={page <= 1 || loading}
            onClick={() => handlePageChange(page - 1)}
          >
            <ChevronLeft className="size-3.5" />
            上一页
          </Button>

          <span className="px-2 text-xs font-medium text-muted-foreground tabular-nums sm:hidden">
            第 {page} / {effectiveTotalPages} 页
          </span>

          <div className="hidden items-center gap-1 sm:flex">
            {pageTokens.map((token) =>
              typeof token === "number" ? (
                <Button
                  key={token}
                  type="button"
                  variant={token === page ? "default" : "ghost"}
                  size="sm"
                  className="h-8 min-w-8 px-2 text-xs tabular-nums"
                  disabled={loading}
                  onClick={() => handlePageChange(token)}
                  aria-current={token === page ? "page" : undefined}
                >
                  {token}
                </Button>
              ) : (
                <span
                  key={token}
                  className="px-1 text-xs text-muted-foreground select-none"
                >
                  …
                </span>
              )
            )}
          </div>

          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-8 gap-1 px-2.5 text-xs"
            disabled={!canGoNext}
            onClick={() => handlePageChange(page + 1)}
          >
            下一页
            <ChevronRight className="size-3.5" />
          </Button>
        </nav>
      ) : null}
    </section>
  );
}
