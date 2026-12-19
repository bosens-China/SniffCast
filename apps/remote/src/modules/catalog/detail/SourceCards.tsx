import { useState } from "react";
import type { CatalogCard, CatalogMagnetItem } from "@sniffcast/shared";
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  Download,
  Magnet,
  Play,
} from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent } from "@sniffcast/ui/card";

interface SourceCardsProps {
  mode: "movie" | "series";
  title: string;
  posterUrl: string;
  onlineItems: CatalogCard[];
  magnetLinks: CatalogMagnetItem[];
  errors: Record<string, string>;
  torrAvailable: boolean;
  onSniffOnline: (card: CatalogCard) => void;
  onSelectMagnet: (magnet: CatalogMagnetItem, title: string, posterUrl?: string) => void;
  onInstallTorrServer: () => void;
}

export function SourceCards({
  mode,
  title,
  posterUrl,
  onlineItems,
  magnetLinks,
  errors,
  torrAvailable,
  onSniffOnline,
  onSelectMagnet,
  onInstallTorrServer,
}: SourceCardsProps) {
  const [showMoreOnline, setShowMoreOnline] = useState(false);
  const [seriesSourcesOpen, setSeriesSourcesOpen] = useState(false);

  const renderMagnetSection = () => (
    <div className="space-y-2.5">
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
    </div>
  );

  if (mode === "series") {
    const summary = [
      onlineItems.length > 0 ? `4k 源 ${onlineItems.length} 个` : "",
      magnetLinks.length > 0 ? `磁力 ${magnetLinks.length} 个` : "",
    ]
      .filter(Boolean)
      .join(" · ");

    return (
      <Card className="border-border bg-card">
        <CardContent className="p-3">
          <button
            type="button"
            onClick={() => setSeriesSourcesOpen((prev) => !prev)}
            className="flex w-full cursor-pointer items-center justify-between gap-2 text-left"
          >
            <div className="flex min-w-0 items-center gap-2">
              <span className="text-xs font-semibold text-foreground">
                备选片源与高清磁力
              </span>
              {summary ? (
                <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
                  {summary}
                </Badge>
              ) : null}
            </div>
            {seriesSourcesOpen ? (
              <ChevronUp className="size-4 shrink-0 text-muted-foreground" />
            ) : (
              <ChevronDown className="size-4 shrink-0 text-muted-foreground" />
            )}
          </button>

          {seriesSourcesOpen ? (
            <div className="mt-3 space-y-3 border-t border-border/70 pt-3">
              {onlineItems.length > 0 ? (
                <div className="space-y-2">
                  <div className="text-xs font-medium text-muted-foreground">
                    4k影视 其他条目
                  </div>
                  {onlineItems.map((item) => (
                    <div
                      key={item.id}
                      className="flex items-center justify-between gap-2 rounded-xl border border-border/70 bg-muted/30 px-3 py-2"
                    >
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-xs font-medium text-foreground">
                          {item.title}
                        </p>
                        <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-muted-foreground">
                          {item.year ? <span>{item.year}</span> : null}
                          {item.badge ? <span>· {item.badge}</span> : null}
                        </div>
                      </div>
                      <Button
                        type="button"
                        size="sm"
                        variant="secondary"
                        className="h-7 shrink-0 px-2.5 text-xs"
                        onClick={() => onSniffOnline(item)}
                      >
                        <Play className="size-3 fill-current" />
                        解析播
                      </Button>
                    </div>
                  ))}
                </div>
              ) : null}
              {renderMagnetSection()}
            </div>
          ) : null}
        </CardContent>
      </Card>
    );
  }

  const primaryOnline = onlineItems[0] ?? null;
  const extraOnline = onlineItems.slice(1);

  return (
    <div className="flex flex-col gap-3.5">
      <Card className="border-border bg-card">
        <CardContent className="space-y-2.5 p-3.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
              <Play className="size-3.5 text-foreground" />
              <span>在线秒播 · 4k影视</span>
            </div>
            <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">
              优先推荐
            </Badge>
          </div>

          {primaryOnline ? (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-muted/40 p-3">
                <div className="min-w-0 flex-1 space-y-0.5">
                  <p className="truncate text-sm font-semibold text-foreground">
                    {primaryOnline.title}
                  </p>
                  <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
                    {primaryOnline.year ? <span>{primaryOnline.year}</span> : null}
                    {primaryOnline.badge ? <span>· {primaryOnline.badge}</span> : null}
                    <span>· 无需 TorrServer</span>
                  </div>
                </div>
                <Button
                  type="button"
                  size="sm"
                  className="h-9 shrink-0 px-4 text-xs font-semibold"
                  onClick={() => onSniffOnline(primaryOnline)}
                >
                  <Play className="size-3.5 fill-current" />
                  立即在线播放
                </Button>
              </div>

              {extraOnline.length > 0 ? (
                <div className="space-y-2">
                  <button
                    type="button"
                    onClick={() => setShowMoreOnline((prev) => !prev)}
                    className="inline-flex cursor-pointer items-center gap-1 text-[11px] font-medium text-muted-foreground transition-colors hover:text-foreground"
                  >
                    <span>
                      {showMoreOnline
                        ? "收起其他在线源"
                        : `切换其他在线源（${extraOnline.length}）`}
                    </span>
                    {showMoreOnline ? (
                      <ChevronUp className="size-3.5" />
                    ) : (
                      <ChevronDown className="size-3.5" />
                    )}
                  </button>

                  {showMoreOnline ? (
                    <div className="space-y-1.5">
                      {extraOnline.map((item) => (
                        <div
                          key={item.id}
                          className="flex items-center justify-between gap-2 rounded-xl border border-border/70 bg-muted/25 px-3 py-2"
                        >
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-xs font-medium text-foreground">
                              {item.title}
                            </p>
                            <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-muted-foreground">
                              {item.year ? <span>{item.year}</span> : null}
                              {item.badge ? <span>· {item.badge}</span> : null}
                            </div>
                          </div>
                          <Button
                            type="button"
                            size="sm"
                            variant="secondary"
                            className="h-7 shrink-0 px-2.5 text-xs"
                            onClick={() => onSniffOnline(item)}
                          >
                            <Play className="size-3 fill-current" />
                            解析投屏
                          </Button>
                        </div>
                      ))}
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          ) : (
            <p className="text-xs text-muted-foreground">
              {errors["4kvm"] || "暂未在 4k影视 匹配到在线片源，可优先选用下方磁力资源。"}
            </p>
          )}
        </CardContent>
      </Card>

      <Card className="border-border bg-card">
        <CardContent className="p-3.5">{renderMagnetSection()}</CardContent>
      </Card>
    </div>
  );
}
