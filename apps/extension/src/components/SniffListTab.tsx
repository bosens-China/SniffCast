import { useState } from "react";
import {
  AlertTriangle,
  Film,
  RefreshCw,
  Sparkles,
  Trash2,
} from "lucide-react";
import type { SniffedMedia } from "@sniffcast/shared";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  MASTER_VARIANT_VALUE,
  SniffMediaCard,
  hasSeparateAudioRendition,
} from "@/components/SniffMediaCard";
import { useAppStore } from "@/store/useAppStore";

export function SniffListTab() {
  const tabSnapshot = useAppStore((s) => s.tabSnapshot);
  const status = useAppStore((s) => s.status);
  const selectedDevice = useAppStore((s) => s.selectedDevice);
  const busyAction = useAppStore((s) => s.busyAction);
  const activeCastJob = useAppStore((s) => s.activeCastJob);
  const castSniffedMedia = useAppStore((s) => s.castSniffedMedia);
  const refreshTabSnapshot = useAppStore((s) => s.refreshTabSnapshot);
  const clearSniffed = useAppStore((s) => s.clearSniffed);
  const summonFloatingRemote = useAppStore((s) => s.summonFloatingRemote);
  const showToast = useAppStore((s) => s.showToast);

  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [selectedVariantById, setSelectedVariantById] = useState<
    Record<string, string>
  >({});

  const media = tabSnapshot?.media || [];
  const videoSummary = tabSnapshot?.videoSummary;
  const isAnyCasting =
    activeCastJob?.status === "casting" &&
    (activeCastJob.tabId === undefined ||
      activeCastJob.tabId === tabSnapshot?.tabId ||
      (Boolean(selectedDevice?.location) &&
        activeCastJob.deviceKey === selectedDevice?.location));

  function getSelectedVariantValue(item: SniffedMedia): string | null {
    const variants = item.variants;
    if (!variants || variants.length <= 1) return null;
    const picked = selectedVariantById[item.id];
    if (
      picked === MASTER_VARIANT_VALUE ||
      (picked && variants.some((v) => v.url === picked))
    ) {
      return picked;
    }
    if (hasSeparateAudioRendition(item.manifestText)) {
      return MASTER_VARIANT_VALUE;
    }
    return variants[0].url;
  }

  function buildCastItem(item: SniffedMedia): SniffedMedia {
    const variants = item.variants;
    const selectedValue = getSelectedVariantValue(item);
    if (!variants || variants.length <= 1 || !selectedValue) return item;
    if (selectedValue === MASTER_VARIANT_VALUE) {
      return { ...item, format: "hls" };
    }
    const chosenVariant =
      variants.find((v) => v.url === selectedValue) ?? variants[0];
    const isSpecificVariant = chosenVariant.url !== item.url;
    return {
      ...item,
      url: chosenVariant.url,
      format: "hls",
      resolution: chosenVariant.resolution || item.resolution,
      manifestText: isSpecificVariant ? undefined : item.manifestText,
    };
  }

  async function handleCopy(item: SniffedMedia) {
    try {
      const targetUrl = buildCastItem(item).url;
      await navigator.clipboard.writeText(targetUrl);
      setCopiedId(item.id);
      showToast("已复制真实媒体地址");
      setTimeout(() => setCopiedId(null), 1500);
    } catch {
      showToast("复制失败", "error");
    }
  }

  return (
    <div className="space-y-2.5">
      <div className="flex items-center justify-between gap-2 rounded-xl border border-border bg-muted/45 px-3 py-2 text-[11px]">
        <div className="flex items-center gap-1.5 min-w-0">
          {videoSummary?.hasBlobVideo ? (
            <>
              <Sparkles className="size-3.5 shrink-0 text-primary" />
              <span className="truncate text-foreground">
                检测到页面{" "}
                <code className="rounded bg-primary/12 px-1 text-[10px] text-primary">
                  blob:
                </code>{" "}
                流媒体
                {media.length > 0
                  ? ` · 已还原 ${media.length} 条真实源`
                  : " · 等待捕获底层流"}
              </span>
            </>
          ) : videoSummary?.hasVideoTag ? (
            <>
              <Film className="size-3.5 shrink-0 text-emerald-500" />
              <span className="truncate text-foreground">
                检测到网页视频元素 · 共捕获 {media.length} 条可投流
              </span>
            </>
          ) : (
            <>
              <Film className="size-3.5 shrink-0 text-muted-foreground" />
              <span className="truncate text-muted-foreground">
                正在静默监听当前页网络媒体流（m3u8 / mp4 / blob 底层源）
              </span>
            </>
          )}
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={() => void refreshTabSnapshot()}
            title="刷新当前页嗅探结果"
          >
            <RefreshCw className="size-3" />
          </Button>
          {media.length > 0 && (
            <Button
              variant="ghost"
              size="icon-sm"
              onClick={() => void clearSniffed()}
              title="清空当前页列表"
            >
              <Trash2 className="size-3" />
            </Button>
          )}
        </div>
      </div>

      {videoSummary?.hasBlobVideo && media.length === 0 && (
        <Card className="border-amber-500/30 bg-amber-500/[0.06]">
          <CardContent className="p-3 flex items-start gap-2.5 text-xs">
            <AlertTriangle className="size-4 shrink-0 text-amber-500 mt-0.5" />
            <div className="space-y-1">
              <p className="font-medium">
                当前页使用 <code className="text-[11px]">blob:</code> MSE
                播放，但尚未抓到底层源流
              </p>
              <p className="text-[11px] text-muted-foreground leading-relaxed">
                {videoSummary.isDrmSuspected
                  ? "检测到 EME/DRM 加密标记，此类受保护视频无法直接反代到 DLNA 电视。"
                  : "请先在网页里点击播放或刷新一次页面，让浏览器重新拉取 .m3u8 / 媒体索引，SniffCast 会自动把 blob 关联到真实流地址。"}
              </p>
            </div>
          </CardContent>
        </Card>
      )}

      {media.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border py-8 px-4 text-center">
          <Film className="size-7 text-muted-foreground/50 mb-2" />
          <p className="text-xs font-medium text-foreground">
            当前页面暂未捕获到有效视频流
          </p>
          <p className="mt-1 text-[11px] text-muted-foreground max-w-[280px] leading-relaxed">
            打开视频页并点击播放，插件会自动识别固定直链与主流{" "}
            <code className="rounded bg-muted px-1">blob:</code> 底层{" "}
            <code className="rounded bg-muted px-1">.m3u8</code>{" "}
            源，并过滤小图与贴片广告。
          </p>
        </div>
      ) : (
        <div className="space-y-2">
          {media.map((item) => {
            const isBusy = busyAction === item.id;
            const isCastingThis =
              isBusy || (isAnyCasting && activeCastJob?.targetKey === item.id);
            return (
              <SniffMediaCard
                key={item.id}
                item={item}
                status={status}
                hasSelectedDevice={Boolean(selectedDevice)}
                isCastingThis={isCastingThis}
                isAnyCasting={isAnyCasting}
                copied={copiedId === item.id}
                selectedVariantValue={getSelectedVariantValue(item)}
                onSelectVariant={(val) =>
                  setSelectedVariantById((prev) => ({
                    ...prev,
                    [item.id]: val,
                  }))
                }
                onCopy={() => void handleCopy(item)}
                onCast={() => void castSniffedMedia(buildCastItem(item))}
                onSummonRemote={() => void summonFloatingRemote()}
              />
            );
          })}
        </div>
      )}
    </div>
  );
}
