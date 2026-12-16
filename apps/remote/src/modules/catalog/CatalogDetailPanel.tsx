import { useState } from "react";
import type {
  CatalogCard,
  CatalogDetailResponse,
  CatalogMagnetItem,
} from "@sniffcast/shared";
import {
  AlertTriangle,
  ArrowLeft,
  Download,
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
  onSelectMagnet,
  onInstallTorrServer,
  onOpenSettings,
}: CatalogDetailPanelProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);

  const title = detail?.title || seed?.title || "影片详情";
  const year = detail?.year || seed?.year || "";
  const rating = detail?.rating || seed?.rating || "";
  const posterUrl = detail?.poster_url || seed?.poster_url || "";
  const imgFailed = Boolean(posterUrl && failedSrc === posterUrl);
  const onlineItems = detail?.online_items ?? [];
  const magnetLinks = detail?.magnet_links ?? [];
  const errors = detail?.errors ?? {};
  const torrAvailable = torrserverReady ?? detail?.torrserver_available ?? true;

  return (
    <section className="flex flex-col gap-3">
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

      <Card className="border-border bg-card">
        <CardContent className="flex items-start gap-3 p-3.5">
          {posterUrl && !imgFailed ? (
            <img
              src={posterUrl}
              alt={title}
              onError={() => setFailedSrc(posterUrl)}
              className="aspect-[2/3] w-16 shrink-0 rounded-lg border border-border/70 bg-muted object-cover sm:w-20"
            />
          ) : (
            <div className="flex aspect-[2/3] w-16 shrink-0 items-center justify-center rounded-lg border border-border/70 bg-muted text-muted-foreground/60 sm:w-20">
              <Film className="size-6" />
            </div>
          )}

          <div className="min-w-0 flex-1 space-y-1.5">
            <h2 className="text-sm font-semibold text-foreground sm:text-base">
              {title}
            </h2>
            <div className="flex flex-wrap items-center gap-1.5">
              {rating ? (
                <Badge variant="secondary" className="gap-1 px-1.5 py-0 text-[11px]">
                  <Star className="size-3 fill-amber-400 text-amber-400" />
                  豆瓣 {rating}
                </Badge>
              ) : null}
              {year ? (
                <Badge variant="outline" className="px-1.5 py-0 text-[11px]">
                  {year}
                </Badge>
              ) : null}
            </div>
            <p className="text-[11px] leading-snug text-muted-foreground">
              默认优先展示 4k影视 在线秒播，同时保留磁力熊高清磁力作为备选。
            </p>
          </div>
        </CardContent>
      </Card>

      {loading ? (
        <Card className="border-border bg-card">
          <CardContent className="flex items-center justify-center gap-2 py-8 text-xs text-muted-foreground">
            <Loader2 className="size-4 animate-spin text-foreground" />
            <span>正在匹配在线播放源与磁力资源...</span>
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
                <div className="space-y-2">
                  {onlineItems.map((item) => (
                    <div
                      key={item.id}
                      className="flex items-center justify-between gap-2 rounded-xl border border-border/70 bg-muted/35 px-3 py-2"
                    >
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-xs font-medium text-foreground">
                          {item.title}
                        </p>
                        <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-muted-foreground">
                          {item.year ? <span>{item.year}</span> : null}
                          {item.badge ? <span>· {item.badge}</span> : null}
                          <span>· 无需 TorrServer</span>
                        </div>
                      </div>
                      <Button
                        type="button"
                        size="sm"
                        className="h-7 shrink-0 px-2.5 text-xs"
                        onClick={() => onSniffOnline(item)}
                      >
                        <Play className="size-3 fill-current" />
                        解析投屏
                      </Button>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-muted-foreground">
                  {errors["4kvm"] || "暂未在 4k影视 匹配到在线片源，可优先选用下方磁力资源。"}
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
                  {magnetLinks.length > 0 ? `${magnetLinks.length} 个版本` : "磁力备选"}
                </Badge>
              </div>

              {!torrAvailable ? (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/35 bg-muted/40 px-3 py-2 text-[11px] text-muted-foreground">
                  <div className="flex min-w-0 flex-1 items-start gap-2">
                    <AlertTriangle className="mt-0.5 size-3.5 shrink-0 text-amber-500" />
                    <span>
                      磁力播放组件 TorrServer 默认未安装，点击下方任意磁力或右侧按钮即可按当前系统一键初始化。
                    </span>
                  </div>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="h-7 shrink-0 px-2.5 text-[11px]"
                    onClick={onInstallTorrServer}
                  >
                    <Download className="size-3" />
                    初始化安装
                  </Button>
                </div>
              ) : null}

              {magnetLinks.length > 0 ? (
                <div className="space-y-2">
                  {magnetLinks.map((magnet) => (
                    <div
                      key={magnet.info_hash}
                      className="flex items-center justify-between gap-2 rounded-xl border border-border/70 bg-muted/25 px-3 py-2"
                    >
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <p className="line-clamp-2 break-all text-xs font-medium text-foreground">
                          {magnet.display_name}
                        </p>
                        {magnet.size_label ? (
                          <span className="inline-block text-[10px] text-muted-foreground">
                            体积 {magnet.size_label}
                          </span>
                        ) : null}
                      </div>
                      <Button
                        type="button"
                        size="sm"
                        variant="secondary"
                        className="h-7 shrink-0 px-2.5 text-xs"
                        onClick={() => onSelectMagnet(magnet, title, posterUrl)}
                      >
                        <Magnet className="size-3" />
                        选集投屏
                      </Button>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-muted-foreground">
                  {errors["cilixiong"] || "暂未在磁力熊找到对应磁力链接。"}
                </p>
              )}
            </CardContent>
          </Card>
        </div>
      )}
    </section>
  );
}
