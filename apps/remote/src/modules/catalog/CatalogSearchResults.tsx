import { useState } from "react";
import type { CatalogCard, CatalogSearchResponse } from "@sniffcast/shared";
import {
  AlertTriangle,
  ArrowLeft,
  ChevronRight,
  Film,
  Loader2,
  Magnet,
  Play,
  Settings2,
  Star,
} from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent } from "@sniffcast/ui/card";

interface CatalogSearchResultsProps {
  query: string;
  loading: boolean;
  result: CatalogSearchResponse | null;
  error: string | null;
  torrserverReady?: boolean;
  onBackToFeed: () => void;
  onSelectItem: (card: CatalogCard) => void;
  onQuickPlayOnline: (card: CatalogCard) => void;
  onOpenSettings: () => void;
}

function SmallPoster({ src, title }: { src: string; title: string }) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  if (!src || failedSrc === src) {
    return (
      <div className="flex aspect-[2/3] w-11 shrink-0 items-center justify-center rounded-lg border border-border/70 bg-muted text-muted-foreground/60">
        <Film className="size-4" />
      </div>
    );
  }
  return (
    <img
      src={src}
      alt={title}
      loading="lazy"
      onError={() => setFailedSrc(src)}
      className="aspect-[2/3] w-11 shrink-0 rounded-lg border border-border/70 bg-muted object-cover"
    />
  );
}

export function CatalogSearchResults({
  query,
  loading,
  result,
  error,
  torrserverReady,
  onBackToFeed,
  onSelectItem,
  onQuickPlayOnline,
  onOpenSettings,
}: CatalogSearchResultsProps) {
  const onlineItems = result?.online_items ?? [];
  const magnetItems = result?.magnet_items ?? [];
  const sourceErrors = Object.values(result?.errors ?? {});
  const torrAvailable = torrserverReady ?? result?.torrserver_available ?? true;
  const totalCount = onlineItems.length + magnetItems.length;

  return (
    <section className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 shrink-0 px-2 text-xs"
            onClick={onBackToFeed}
          >
            <ArrowLeft className="size-3.5" />
            返回榜单
          </Button>
          <span className="truncate text-xs font-medium text-foreground">
            搜索「{query}」
          </span>
        </div>
        {!loading && result ? (
          <span className="shrink-0 text-[11px] text-muted-foreground">
            共 {totalCount} 条
          </span>
        ) : null}
      </div>

      {loading ? (
        <Card className="border-border bg-card">
          <CardContent className="flex items-center justify-center gap-2 py-8 text-xs text-muted-foreground">
            <Loader2 className="size-4 animate-spin text-foreground" />
            <span>正在检索 4k影视 在线流与磁力熊片源...</span>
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
                className="h-6 px-2 text-[11px]"
                onClick={onOpenSettings}
              >
                <Settings2 className="size-3" />
                站点设置
              </Button>
            </div>
          ) : null}

          <div className="grid grid-cols-1 items-start gap-3.5 lg:grid-cols-2">
          <Card className="border-border bg-card">
            <CardContent className="space-y-2.5 p-3">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                  <Play className="size-3.5 text-foreground" />
                  <span>在线秒播 · 4k影视</span>
                </div>
                <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">
                  优先推荐
                </Badge>
              </div>

              {onlineItems.length > 0 ? (
                <div className="divide-y divide-border/60">
                  {onlineItems.map((item) => (
                    <div
                      key={item.id}
                      className="flex items-center gap-2.5 py-2 first:pt-0 last:pb-0"
                    >
                      <button
                        type="button"
                        onClick={() => onSelectItem(item)}
                        className="flex min-w-0 flex-1 cursor-pointer items-center gap-2.5 text-left"
                      >
                        <SmallPoster src={item.poster_url} title={item.title} />
                        <div className="min-w-0 flex-1 space-y-0.5">
                          <p className="truncate text-xs font-medium text-foreground">
                            {item.title}
                          </p>
                          <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-muted-foreground">
                            {item.year ? <span>{item.year}</span> : null}
                            {item.badge ? (
                              <Badge
                                variant="outline"
                                className="px-1 py-0 text-[10px]"
                              >
                                {item.badge}
                              </Badge>
                            ) : null}
                            <span>点击看双源详情</span>
                          </div>
                        </div>
                      </button>

                      <Button
                        type="button"
                        size="sm"
                        className="h-7 shrink-0 px-2.5 text-xs"
                        onClick={() => onQuickPlayOnline(item)}
                      >
                        <Play className="size-3 fill-current" />
                        解析播
                      </Button>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="py-2 text-xs text-muted-foreground">
                  暂未在 4k影视 找到相关在线影片。
                </p>
              )}
            </CardContent>
          </Card>

          <Card className="border-border bg-card">
            <CardContent className="space-y-2.5 p-3">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                  <Magnet className="size-3.5 text-muted-foreground" />
                  <span>高清磁力 · 磁力熊</span>
                </div>
                <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
                  {torrAvailable ? "4K / 多字幕" : "需 TorrServer"}
                </Badge>
              </div>

              {magnetItems.length > 0 ? (
                <div className="divide-y divide-border/60">
                  {magnetItems.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => onSelectItem(item)}
                      className="flex w-full cursor-pointer items-center gap-2.5 py-2 text-left transition-colors first:pt-0 last:pb-0 hover:opacity-90"
                    >
                      <SmallPoster src={item.poster_url} title={item.title} />
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <p className="truncate text-xs font-medium text-foreground">
                          {item.title}
                        </p>
                        <div className="flex flex-wrap items-center gap-2 text-[10px] text-muted-foreground">
                          {item.rating ? (
                            <span className="inline-flex items-center gap-0.5 text-foreground">
                              <Star className="size-2.5 fill-amber-400 text-amber-400" />
                              {item.rating}
                            </span>
                          ) : null}
                          {item.year ? <span>{item.year}</span> : null}
                          <span>查看磁力与在线源</span>
                        </div>
                      </div>
                      <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
                    </button>
                  ))}
                </div>
              ) : (
                <p className="py-2 text-xs text-muted-foreground">
                  暂未在磁力熊找到相关磁力资源。
                </p>
              )}
            </CardContent>
          </Card>
          </div>
        </>
      )}
    </section>
  );
}
