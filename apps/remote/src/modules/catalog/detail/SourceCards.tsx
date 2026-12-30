import { useState } from "react";
import type {
  CatalogCard,
  CatalogMagnetItem,
  CatalogResolveMode,
  CatalogSourceKind,
  PlaybackStatus,
} from "@sniffcast/shared";
import {
  AlertTriangle,
  Cast,
  ChevronDown,
  ChevronUp,
  Download,
  ListVideo,
  Loader2,
  Magnet,
  Play,
} from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent } from "@sniffcast/ui/card";
import { cn } from "@sniffcast/ui/utils";
import { InlineMagnetList } from "@/modules/cast/InlineMagnetList";
import type { RequireDeviceFn } from "@/modules/devices/helpers";
import { useViewport } from "@/modules/viewport/useViewport";

interface SourceCardsProps {
  mode: "movie" | "series";
  resolveMode?: CatalogResolveMode;
  seedSource?: CatalogSourceKind;
  title: string;
  posterUrl: string;
  primarySourceUrl?: string;
  onlineItems: CatalogCard[];
  magnetLinks: CatalogMagnetItem[];
  errors: Record<string, string>;
  torrAvailable: boolean;
  hasSelectedDevice: boolean;
  castingTargetKey?: string | null;
  onOpenDetail: (card: CatalogCard) => void;
  onCastOnline: (card: CatalogCard) => void;
  onRequireTorrServer: (label: string, onReady: () => void) => void;
  onRequireDevice: RequireDeviceFn;
  onCastSuccess: (status: PlaybackStatus) => void;
  onInstallTorrServer: () => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function SourceCards({
  mode,
  resolveMode = "aggregate",
  seedSource,
  title,
  posterUrl,
  primarySourceUrl,
  onlineItems,
  magnetLinks,
  errors,
  torrAvailable,
  hasSelectedDevice,
  castingTargetKey,
  onOpenDetail,
  onCastOnline,
  onRequireTorrServer,
  onRequireDevice,
  onCastSuccess,
  onInstallTorrServer,
  onToast,
}: SourceCardsProps) {
  const { isDesktop } = useViewport();
  const isTouch = !isDesktop;
  const [showMoreOnline, setShowMoreOnline] = useState(false);
  const [seriesSourcesOpen, setSeriesSourcesOpen] = useState(false);
  const rowBtnClass = cn(
    "shrink-0 text-xs",
    isTouch ? "h-9 px-3" : "h-7 px-2.5"
  );

  const renderOnlineRow = (item: CatalogCard, surfaceClass: string) => {
    const isCasting = castingTargetKey === item.detail_url;
    const isDirectMovie = item.media_kind === "movie";
    const isDrama = item.media_kind === "drama";
    return (
      <div
        key={item.id}
        className={`flex items-center justify-between gap-2 rounded-xl border border-border/70 px-3 py-2 ${surfaceClass}`}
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
        {isDirectMovie ? (
          <Button
            type="button"
            size="sm"
            variant="secondary"
            className={rowBtnClass}
            disabled={isCasting}
            onClick={() => onCastOnline(item)}
          >
            {isCasting ? (
              <Loader2 className="size-3 animate-spin" />
            ) : (
              <Cast className="size-3" />
            )}
            {isCasting ? "投屏中" : "投屏"}
          </Button>
        ) : (
          <Button
            type="button"
            size="sm"
            variant="secondary"
            className={rowBtnClass}
            onClick={() => onOpenDetail(item)}
          >
            <ListVideo className="size-3" />
            {isDrama ? "选集" : "详情"}
          </Button>
        )}
      </div>
    );
  };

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
            className={cn(
              "shrink-0",
              isTouch ? "h-9 px-3 text-xs" : "h-7 px-2.5 text-[11px]"
            )}
            onClick={onInstallTorrServer}
          >
            <Download className="size-3" />
            初始化安装
          </Button>
        </div>
      ) : null}

      {magnetLinks.length > 0 ? (
        <InlineMagnetList
          magnets={magnetLinks}
          title={title}
          posterUrl={posterUrl}
          torrAvailable={torrAvailable}
          hasSelectedDevice={hasSelectedDevice}
          onRequireTorrServer={onRequireTorrServer}
          onRequireDevice={onRequireDevice}
          onCastSuccess={onCastSuccess}
          onToast={onToast}
        />
      ) : (
        <p className="text-xs text-muted-foreground">
          {errors["cilixiong"] || "暂未在磁力熊找到对应磁力链接。"}
        </p>
      )}
    </div>
  );

  if (mode === "series") {
    const showMagnetInSeries = resolveMode !== "source_only" || seedSource !== "4kvm";
    const cleanPrimary = (primarySourceUrl || "").trim();
    const altOnlineItems = cleanPrimary
      ? onlineItems.filter((item) => item.detail_url.trim() !== cleanPrimary)
      : onlineItems.slice(1);
    if (!showMagnetInSeries && altOnlineItems.length === 0) {
      return null;
    }
    const summary = [
      altOnlineItems.length > 0 ? `其他 4k 源 ${altOnlineItems.length} 个` : "",
      showMagnetInSeries && magnetLinks.length > 0 ? `磁力 ${magnetLinks.length} 个` : "",
    ]
      .filter(Boolean)
      .join(" · ");

    return (
      <Card className="border-border bg-card">
        <CardContent className="p-3">
          <button
            type="button"
            onClick={() => setSeriesSourcesOpen((prev) => !prev)}
            className={cn(
              "flex w-full cursor-pointer items-center justify-between gap-2 text-left",
              isTouch ? "min-h-9" : "min-h-7"
            )}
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
              {altOnlineItems.length > 0 ? (
                <div className="space-y-2">
                  <div className="text-xs font-medium text-muted-foreground">
                    4k影视 其他条目
                  </div>
                  {altOnlineItems.map((item) => renderOnlineRow(item, "bg-muted/30"))}
                </div>
              ) : null}
              {showMagnetInSeries ? renderMagnetSection() : null}
            </div>
          ) : null}
        </CardContent>
      </Card>
    );
  }

  const showOnline = resolveMode !== "source_only" || seedSource !== "cilixiong";
  const showMagnet = resolveMode !== "source_only" || seedSource !== "4kvm";
  const primaryOnline = onlineItems[0] ?? null;
  const extraOnline = onlineItems.slice(1);
  const primaryCasting = Boolean(
    primaryOnline && castingTargetKey === primaryOnline.detail_url
  );

  return (
    <div className="flex flex-col gap-3.5">
      {showOnline ? <Card className="border-border bg-card">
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
                    <span>
                      · {primaryOnline.media_kind === "drama" ? "进入全集目录选集投屏" : "一键自动解析并投屏"}
                    </span>
                  </div>
                </div>
                {primaryOnline.media_kind === "drama" ? (
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    className="h-10 w-full shrink-0 px-4 text-xs font-semibold sm:h-9 sm:w-auto"
                    onClick={() => onOpenDetail(primaryOnline)}
                  >
                    <ListVideo className="size-3.5" />
                    查看选集
                  </Button>
                ) : (
                  <Button
                    type="button"
                    size="sm"
                    className="h-10 w-full shrink-0 px-4 text-xs font-semibold sm:h-9 sm:w-auto"
                    disabled={primaryCasting}
                    onClick={() => onCastOnline(primaryOnline)}
                  >
                    {primaryCasting ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <Cast className="size-3.5" />
                    )}
                    {primaryCasting ? "解析投屏中..." : "一键在线投屏"}
                  </Button>
                )}
              </div>

              {extraOnline.length > 0 ? (
                <div className="space-y-2">
                  <button
                    type="button"
                    onClick={() => setShowMoreOnline((prev) => !prev)}
                    className={cn(
                      "inline-flex cursor-pointer items-center gap-1 rounded-md px-1 font-medium text-muted-foreground transition-colors hover:text-foreground",
                      isTouch ? "min-h-9 text-xs" : "min-h-7 text-[11px]"
                    )}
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
                      {extraOnline.map((item) => renderOnlineRow(item, "bg-muted/25"))}
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          ) : (
            <p className="text-xs text-muted-foreground">
              {errors["4kvm"] ||
                (showMagnet
                  ? "暂未在 4k影视 匹配到在线片源，可优先选用下方磁力资源。"
                  : "暂未在 4k影视 匹配到在线片源。")}
            </p>
          )}
        </CardContent>
      </Card> : null}

      {showMagnet ? (
        <Card className="border-border bg-card">
          <CardContent className="p-3.5">{renderMagnetSection()}</CardContent>
        </Card>
      ) : null}
    </div>
  );
}
