import { useState } from "react";
import type { CatalogCard, CatalogSearchResponse, CatalogYouTubeItem } from "@sniffcast/shared";
import {
  AlertTriangle, ArrowLeft, Cast, ChevronRight, Film, ListVideo, Loader2, Magnet, Play, Settings2, Star,
} from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent } from "@sniffcast/ui/card";
import { cn } from "@sniffcast/ui/utils";
import type { SearchSourceTab } from "@/modules/routing/routes";
import { useViewport } from "@/modules/viewport/useViewport";
import { YouTubeSearchSection } from "./detail/YouTubeSearchSection";

interface CatalogSearchResultsProps {
  query: string;
  selectedTab: SearchSourceTab;
  loading: boolean;
  result: CatalogSearchResponse | null;
  error: string | null;
  youtubeHasMore: boolean;
  youtubeLoadingMore: boolean;
  torrserverReady?: boolean;
  castingTargetKey?: string | null;
  onSelectTab: (tab: SearchSourceTab) => void;
  onBackToFeed: () => void;
  onSelectItem: (card: CatalogCard) => void;
  onPrefetchItem?: (card: CatalogCard) => void;
  onCastOnline: (card: CatalogCard) => void;
  onCastYouTube: (item: CatalogYouTubeItem) => void;
  onOpenYouTubeOptions: (item: CatalogYouTubeItem) => void;
  onLoadMoreYouTube: () => void;
  onOpenSettings: () => void;
}

function CardBackdropPoster({
  src,
  title,
  topBadge,
  rating,
  isCasting,
}: {
  src: string;
  title: string;
  topBadge?: string;
  rating?: string;
  isCasting?: boolean;
}) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const showImage = Boolean(src && failedSrc !== src);
  return (
    <div className="relative aspect-video w-32 shrink-0 overflow-hidden rounded-lg border border-border/60 bg-muted sm:w-36">
      {showImage ? (
        <>
          <img
            src={src}
            alt=""
            aria-hidden="true"
            loading="lazy"
            className="absolute inset-0 h-full w-full scale-110 object-cover opacity-35 blur-md"
          />
          <img
            src={src}
            alt={title}
            loading="lazy"
            onError={() => setFailedSrc(src)}
            className="relative z-10 mx-auto h-full w-auto object-contain transition-transform duration-200 group-hover:scale-[1.03]"
          />
        </>
      ) : (
        <div className="flex h-full w-full items-center justify-center text-muted-foreground/60">
          <Film className="size-5" />
        </div>
      )}
      {rating ? (
        <span className="absolute top-1 left-1 z-20 inline-flex items-center gap-0.5 rounded bg-black/80 px-1 py-0.5 text-[9px] leading-none font-medium text-white backdrop-blur-xs">
          <Star className="size-2 fill-amber-400 text-amber-400" />
          {rating}
        </span>
      ) : topBadge ? (
        <span className="absolute top-1 left-1 z-20 max-w-[85%] truncate rounded bg-black/80 px-1 py-0.5 text-[9px] leading-none font-medium text-white backdrop-blur-xs">
          {topBadge}
        </span>
      ) : null}
      {isCasting ? (
        <span className="absolute inset-0 z-30 flex items-center justify-center bg-black/60 text-white backdrop-blur-xs">
          <Loader2 className="size-4 animate-spin" />
        </span>
      ) : null}
    </div>
  );
}

export function CatalogSearchResults({
  query, selectedTab, loading, result, error,
  youtubeHasMore, youtubeLoadingMore, torrserverReady, castingTargetKey,
  onSelectTab, onBackToFeed, onSelectItem, onPrefetchItem, onCastOnline,
  onCastYouTube, onOpenYouTubeOptions, onLoadMoreYouTube, onOpenSettings,
}: CatalogSearchResultsProps) {
  const { isDesktop } = useViewport();
  const isTouch = !isDesktop;
  const iconBtnClass = cn("rounded-full", isTouch ? "size-8" : "size-7");
  const onlineItems = result?.online_items ?? [];
  const youtubeItems = result?.youtube_items ?? [];
  const magnetItems = result?.magnet_items ?? [];
  const errors = result?.errors ?? {};
  const sourceErrors = Object.values(errors);
  const torrAvailable = torrserverReady ?? result?.torrserver_available ?? true;
  const totalCount = onlineItems.length + youtubeItems.length + magnetItems.length;

  const tabs: Array<{ id: SearchSourceTab; label: string; count: string }> = [
    { id: "all", label: "全部", count: `${totalCount}${youtubeHasMore ? "+" : ""}` },
    { id: "online", label: "在线 4k", count: String(onlineItems.length) },
    { id: "youtube", label: "YouTube", count: `${youtubeItems.length}${youtubeHasMore ? "+" : ""}` },
    { id: "magnet", label: "磁力熊", count: String(magnetItems.length) },
  ];

  const renderOnlineSection = () => (
    <Card className="border-0 bg-transparent shadow-none sm:border sm:border-border sm:bg-card">
      <CardContent className="space-y-3 p-0 sm:p-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
            <Play className="size-3.5 text-muted-foreground" />
            <span>在线秒播 · 4k影视</span>
            <Badge variant="outline" className="px-1.5 py-0 text-[10px] tabular-nums">
              {onlineItems.length}
            </Badge>
          </div>
          <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">
            优先推荐
          </Badge>
        </div>

        {onlineItems.length > 0 ? (
          <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2 lg:grid-cols-3">
            {onlineItems.map((item) => {
              const isDrama = item.media_kind === "drama";
              const isDirectMovie = item.media_kind === "movie";
              const isCasting = castingTargetKey === item.detail_url;
              return (
                <div
                  key={item.id}
                  onMouseEnter={() => onPrefetchItem?.(item)}
                  onFocus={() => onPrefetchItem?.(item)}
                  onPointerEnter={() => onPrefetchItem?.(item)}
                  className={cn(
                    "group flex h-full min-w-0 items-center gap-3 rounded-xl border bg-muted/25 p-2.5 transition-colors",
                    isCasting ? "border-foreground/40 bg-muted/55" : "border-border/70 hover:border-border hover:bg-muted/45"
                  )}
                >
                  <button
                    type="button" onClick={() => onSelectItem(item)}
                    className="flex min-w-0 flex-1 cursor-pointer items-center gap-3 text-left"
                    aria-label={`查看 ${item.title} 详情`}
                  >
                    <CardBackdropPoster src={item.poster_url} title={item.title} topBadge={item.badge} isCasting={isCasting} />
                    <div className="flex min-h-[68px] min-w-0 flex-1 flex-col justify-center gap-0.5 sm:min-h-[76px]">
                      <p className="line-clamp-2 text-xs leading-snug font-medium text-foreground group-hover:text-primary">{item.title}</p>
                      <p className="truncate text-[11px] text-muted-foreground">
                        {[isDrama ? "多集剧集" : "在线片源", item.year || item.badge].filter(Boolean).join(" · ")}
                      </p>
                    </div>
                  </button>
                  <div className="flex shrink-0 items-center gap-0.5">
                    {isDirectMovie ? (
                      <Button
                        type="button" size="icon-sm" variant="secondary"
                        className={cn(iconBtnClass, "hover:bg-primary hover:text-primary-foreground")}
                        disabled={isCasting} onClick={() => onCastOnline(item)}
                        title="投屏" aria-label={`投屏 ${item.title}`}
                      >
                        {isCasting ? <Loader2 className="size-3.5 animate-spin" /> : <Cast className="size-3.5" />}
                      </Button>
                    ) : (
                      <Button
                        type="button" size="icon-sm" variant="ghost"
                        className={cn(iconBtnClass, "text-muted-foreground hover:text-foreground")}
                        onClick={() => onSelectItem(item)}
                        title={isDrama ? "选集" : "详情"}
                        aria-label={`${isDrama ? "选集" : "详情"} ${item.title}`}
                      >
                        <ListVideo className="size-3.5" />
                      </Button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="py-1 text-xs text-muted-foreground">
            {errors["4kvm"] || "暂未在 4k影视 找到相关在线影片。"}
          </p>
        )}
      </CardContent>
    </Card>
  );

  const renderMagnetSection = () => (
    <Card className="border-0 bg-transparent shadow-none sm:border sm:border-border sm:bg-card">
      <CardContent className="space-y-3 p-0 sm:p-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
            <Magnet className="size-3.5 text-muted-foreground" />
            <span>高清磁力 · 磁力熊</span>
            <Badge variant="outline" className="px-1.5 py-0 text-[10px] tabular-nums">
              {magnetItems.length}
            </Badge>
          </div>
          <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
            {torrAvailable ? "4K / 多字幕" : "需 TorrServer"}
          </Badge>
        </div>

        {magnetItems.length > 0 ? (
          <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2 lg:grid-cols-3">
            {magnetItems.map((item) => (
              <div
                key={item.id}
                onMouseEnter={() => onPrefetchItem?.(item)}
                onFocus={() => onPrefetchItem?.(item)}
                onPointerEnter={() => onPrefetchItem?.(item)}
                className="group flex h-full min-w-0 items-center gap-3 rounded-xl border border-border/70 bg-muted/25 p-2.5 transition-colors hover:border-border hover:bg-muted/45"
              >
                <button
                  type="button" onClick={() => onSelectItem(item)}
                  className="flex min-w-0 flex-1 cursor-pointer items-center gap-3 text-left"
                  aria-label={`查看 ${item.title} 磁力资源`}
                >
                  <CardBackdropPoster src={item.poster_url} title={item.title} rating={item.rating} />
                  <div className="flex min-h-[68px] min-w-0 flex-1 flex-col justify-center gap-0.5 sm:min-h-[76px]">
                    <p className="line-clamp-2 text-xs leading-snug font-medium text-foreground group-hover:text-primary">{item.title}</p>
                    <p className="truncate text-[11px] text-muted-foreground">
                      {["高清磁力", item.year].filter(Boolean).join(" · ")}
                    </p>
                  </div>
                </button>
                <div className="flex shrink-0 items-center gap-0.5">
                  <Button
                    type="button" size="icon-sm" variant="ghost"
                    className={cn(iconBtnClass, "text-muted-foreground hover:text-foreground")}
                    onClick={() => onSelectItem(item)} title="查看资源" aria-label={`查看 ${item.title} 资源`}
                  >
                    <ChevronRight className="size-3.5" />
                  </Button>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <p className="py-1 text-xs text-muted-foreground">
            {errors["cilixiong"] || "暂未在磁力熊找到相关磁力资源。"}
          </p>
        )}
      </CardContent>
    </Card>
  );

  const renderYouTubeSection = () => (
    <YouTubeSearchSection
      key={query}
      items={youtubeItems}
      hasMore={youtubeHasMore}
      loadingMore={youtubeLoadingMore}
      error={errors["youtube"]}
      castingTargetKey={castingTargetKey}
      onCastYouTube={onCastYouTube}
      onOpenYouTubeOptions={onOpenYouTubeOptions}
      onLoadMore={onLoadMoreYouTube}
    />
  );

  const visibleAllSections = [
    { key: "online", hasItems: onlineItems.length > 0, render: renderOnlineSection },
    { key: "magnet", hasItems: magnetItems.length > 0, render: renderMagnetSection },
    { key: "youtube", hasItems: youtubeItems.length > 0, render: renderYouTubeSection },
  ].filter((section) => section.hasItems);

  return (
    <section className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className={cn("shrink-0 text-xs", isTouch ? "h-9 px-2.5" : "h-7 px-2")}
            onClick={onBackToFeed}
          >
            <ArrowLeft className="size-3.5" />
            返回首页
          </Button>
          <span className="truncate text-xs font-medium text-foreground">
            搜索「{query}」
          </span>
        </div>
        {!loading && result ? (
          <span className="shrink-0 text-[11px] text-muted-foreground tabular-nums">
            共 {totalCount}{youtubeHasMore ? "+" : ""} 条
          </span>
        ) : null}
      </div>

      {loading ? (
        <Card className="border-border bg-card">
          <CardContent className="flex items-center justify-center gap-2 py-8 text-xs text-muted-foreground">
            <Loader2 className="size-4 animate-spin text-foreground" />
            <span>正在并行检索 4k影视、YouTube 与磁力熊片源...</span>
          </CardContent>
        </Card>
      ) : error ? (
        <Card className="border-destructive/35 bg-destructive/5">
          <CardContent className="flex flex-col items-center gap-2 py-6 text-center">
            <AlertTriangle className="size-5 text-destructive" />
            <p className="text-xs text-destructive">{error}</p>
          </CardContent>
        </Card>
      ) : (
        <>
          <div
            role="tablist"
            aria-label="搜索片源筛选"
            className="flex w-full items-center justify-between gap-0.5 rounded-lg border border-border bg-muted/50 p-1 sm:justify-start sm:gap-1 lg:p-0.5"
          >
            {tabs.map((tab) => {
              const active = selectedTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => onSelectTab(tab.id)}
                  className={cn(
                    "inline-flex flex-auto cursor-pointer items-center justify-center gap-1 rounded-md font-medium whitespace-nowrap transition-colors sm:flex-none",
                    isTouch
                      ? "min-h-9 px-1.5 py-1.5 text-[11px] sm:px-3 sm:text-xs"
                      : "min-h-7 px-2.5 py-1 text-xs",
                    active
                      ? "bg-card text-foreground shadow-2xs"
                      : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  <span>{tab.label}</span>
                  <span className="rounded-full bg-muted px-1 text-[10px] text-muted-foreground tabular-nums sm:px-1.5">
                    {tab.count}
                  </span>
                </button>
              );
            })}
          </div>

          {sourceErrors.length > 0 ? (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/35 bg-muted/40 px-3 py-2 text-[11px] text-muted-foreground">
              <div className="flex min-w-0 items-center gap-1.5">
                <AlertTriangle className="size-3.5 shrink-0 text-amber-500" />
                <span className="truncate">{sourceErrors.join("；")}</span>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className={cn("shrink-0", isTouch ? "h-9 px-2.5 text-xs" : "h-7 px-2 text-[11px]")}
                onClick={onOpenSettings}
              >
                <Settings2 className="size-3" />
                站点设置
              </Button>
            </div>
          ) : null}

          {selectedTab === "online" ? (
            renderOnlineSection()
          ) : selectedTab === "youtube" ? (
            renderYouTubeSection()
          ) : selectedTab === "magnet" ? (
            renderMagnetSection()
          ) : visibleAllSections.length > 0 ? (
            <div className="flex flex-col gap-3.5">
              {visibleAllSections.map((section) => (
                <div key={section.key}>{section.render()}</div>
              ))}
            </div>
          ) : (
            <Card className="border-border bg-card">
              <CardContent className="py-8 text-center text-xs text-muted-foreground">
                暂未找到与「{query}」相关的片源，可尝试更换关键词或直接粘贴视频链接。
              </CardContent>
            </Card>
          )}
        </>
      )}
    </section>
  );
}
