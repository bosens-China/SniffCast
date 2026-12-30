import { useState } from "react";
import {
  formatBytes,
  formatDuration,
  getHostname,
  type PageVideoSummary,
  type PlaybackStatus,
  type SniffedMedia,
} from "@sniffcast/shared";
import {
  AlertTriangle,
  Cast,
  Check,
  Copy,
  Film,
  Loader2,
  RotateCw,
  Shield,
  SlidersHorizontal,
  Sparkles,
} from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent } from "@sniffcast/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@sniffcast/ui/select";
import type { RequireDeviceFn } from "@/modules/devices/helpers";
import { remoteApi } from "@/modules/hooks/client";
import {
  MASTER_VARIANT_VALUE,
  formatMediaBadgeLabel,
  formatVariantLabel,
  hasSeparateAudioRendition,
  resolveSelectedVariantValue,
  resolveVariantUrlForCast,
} from "./helpers";

interface SniffMediaSectionProps {
  jobId: string;
  media: SniffedMedia[];
  videoSummary?: PageVideoSummary | null;
  customTitle: string;
  customPoster?: string;
  status: PlaybackStatus | null;
  hasSelectedDevice: boolean;
  onRequireDevice: RequireDeviceFn;
  onCastSuccess: (status: PlaybackStatus) => void;
  onOpenRemote: () => void;
  onToast: (message: string, isError?: boolean) => void;
}

async function copyTextSafely(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fallback below for non-HTTPS LAN origins
  }
  try {
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "true");
    textarea.className = "fixed left-[-9999px] top-0 opacity-0";
    document.body.appendChild(textarea);
    textarea.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(textarea);
    return ok;
  } catch {
    return false;
  }
}

export function SniffMediaSection({
  jobId,
  media,
  videoSummary,
  customTitle,
  customPoster,
  status,
  hasSelectedDevice,
  onRequireDevice,
  onCastSuccess,
  onOpenRemote,
  onToast,
}: SniffMediaSectionProps) {
  const [selectedVariants, setSelectedVariants] = useState<
    Record<string, string>
  >({});
  const [castingId, setCastingId] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const handleCopy = async (item: SniffedMedia) => {
    const selectedValue = resolveSelectedVariantValue(
      item,
      selectedVariants[item.id]
    );
    const variantUrl = resolveVariantUrlForCast(item, selectedValue);
    const ok = await copyTextSafely(variantUrl || item.url);
    if (ok) {
      setCopiedId(item.id);
      onToast("已复制真实媒体地址");
      window.setTimeout(() => {
        setCopiedId((prev) => (prev === item.id ? null : prev));
      }, 1500);
    } else {
      onToast("复制失败，请手动长按复制", true);
    }
  };

  const handleCast = async (item: SniffedMedia, skipDeviceCheck = false) => {
    if (!skipDeviceCheck && !hasSelectedDevice) {
      onRequireDevice(
        () => { void handleCast(item, true); },
        customTitle.trim() || item.title
      );
      return;
    }
    const selectedValue = resolveSelectedVariantValue(
      item,
      selectedVariants[item.id]
    );
    const variantUrl = resolveVariantUrlForCast(item, selectedValue);
    setCastingId(item.id);
    try {
      const next = await remoteApi.castSniffMedia({
        job_id: jobId,
        media_id: item.id,
        ...(variantUrl ? { variant_url: variantUrl } : {}),
        title: customTitle.trim() || item.title,
        poster_url: customPoster || videoSummary?.posterUrl || undefined,
      });
      onCastSuccess(next);
      onToast("已推送视频流至投屏设备");
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setCastingId(null);
    }
  };

  if (media.length === 0 && !videoSummary?.hasBlobVideo && !videoSummary?.isDrmSuspected) {
    return null;
  }

  return (
    <section className="space-y-2">
      <div className="flex items-center justify-between px-0.5">
        <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-foreground">
          {videoSummary?.hasBlobVideo ? (
            <Sparkles className="size-3.5 text-muted-foreground" />
          ) : (
            <Film className="size-3.5 text-muted-foreground" />
          )}
          视频流 ({media.length})
        </span>
        {videoSummary?.hasBlobVideo ? (
          <span className="text-[11px] text-muted-foreground">
            检测到 blob: 流媒体
          </span>
        ) : null}
      </div>

      {videoSummary?.hasBlobVideo && media.length === 0 ? (
        <Card className="border-border bg-muted/45">
          <CardContent className="flex items-start gap-2.5 p-3 text-xs">
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-500" />
            <div className="space-y-0.5">
              <p className="font-medium text-foreground">
                页面使用 <code className="text-[11px]">blob:</code> MSE 播放，暂未还原底层源流
              </p>
              <p className="text-[11px] leading-snug text-muted-foreground">
                {videoSummary.isDrmSuspected
                  ? "检测到 EME/DRM 加密标记，此类受保护视频无法直接反代到 DLNA 设备。"
                  : "该页面可能需要登录后播放，或在电脑端打开登录窗口后重试解析。"}
              </p>
            </div>
          </CardContent>
        </Card>
      ) : null}

      {videoSummary?.isDrmSuspected && media.length > 0 ? (
        <div className="flex items-center gap-2 rounded-xl border border-border bg-muted/50 px-3 py-2 text-[11px] text-muted-foreground">
          <AlertTriangle className="size-3.5 shrink-0 text-amber-500" />
          <span>页面检测到 DRM/EME 标记，部分受保护片段可能无法在智能电视播放。</span>
        </div>
      ) : null}

      <div className="space-y-2">
        {media.map((item) => {
          const variants = item.variants;
          const hasMultiVariants = Boolean(variants && variants.length > 1);
          const isDemuxedAudio = hasSeparateAudioRendition(item.manifestText);
          const selectedVariantValue = resolveSelectedVariantValue(
            item,
            selectedVariants[item.id]
          );
          const chosenVariant =
            selectedVariantValue && selectedVariantValue !== MASTER_VARIANT_VALUE
              ? (variants?.find((v) => v.url === selectedVariantValue) ?? null)
              : null;

          const activeUpstream = status?.media?.upstream_url;
          const activeUrl = status?.media?.url;
          const matchesVariant = Boolean(
            variants?.some((v) => activeUpstream === v.url || activeUrl === v.url)
          );
          const isActiveCast =
            Boolean(activeUrl) &&
            (activeUpstream === item.url || activeUrl === item.url || matchesVariant);
          const isCastingThis = castingId === item.id;

          return (
            <Card
              key={item.id}
              className={
                isCastingThis
                  ? "border-foreground/35 bg-muted/45"
                  : isActiveCast
                    ? "border-foreground/30 bg-card"
                    : "transition-colors hover:border-foreground/25"
              }
            >
              <CardContent className="space-y-2 p-3">
                <div className="flex items-start justify-between gap-2.5">
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-1">
                      {isActiveCast ? (
                        <Badge variant="secondary" className="gap-1 px-1.5 py-0 text-[10px]">
                          <span className="size-1.5 rounded-full bg-emerald-500" />
                          {status?.transport_state === "PAUSED_PLAYBACK"
                            ? "已暂停"
                            : "正在播放"}
                        </Badge>
                      ) : null}
                      <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">
                        {formatMediaBadgeLabel(item.format)}
                      </Badge>
                      {item.sourceKind === "blob_resolved" ? (
                        <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
                          blob 源已还原
                        </Badge>
                      ) : null}
                      {item.hasAntiLeech ? (
                        <Badge variant="outline" className="gap-1 px-1.5 py-0 text-[10px]">
                          <Shield className="size-2.5" />
                          防盗链反代
                        </Badge>
                      ) : null}
                      {!hasMultiVariants && item.resolution ? (
                        <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
                          {item.resolution}
                        </Badge>
                      ) : null}
                    </div>

                    <p
                      className="truncate text-xs font-medium text-foreground"
                      title={item.title}
                    >
                      {item.title}
                    </p>
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-muted-foreground tabular-nums">
                      <span className="max-w-[180px] truncate">
                        {getHostname(chosenVariant?.url || item.url)}
                      </span>
                      {item.durationSec ? (
                        <span>· {formatDuration(item.durationSec)}</span>
                      ) : null}
                      {item.sizeBytes ? (
                        <span>· {formatBytes(item.sizeBytes)}</span>
                      ) : null}
                    </div>
                  </div>

                  <div className="flex shrink-0 items-center gap-1 pt-0.5">
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-sm"
                      onClick={() => void handleCopy(item)}
                      title="复制视频地址"
                      aria-label="复制视频地址"
                    >
                      {copiedId === item.id ? (
                        <Check className="size-3.5 text-emerald-500" />
                      ) : (
                        <Copy className="size-3.5" />
                      )}
                    </Button>
                    {isActiveCast && !isCastingThis ? (
                      <>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-sm"
                          disabled={castingId !== null}
                          onClick={() => void handleCast(item)}
                          title="重新投屏"
                          aria-label="重新投屏"
                        >
                          <RotateCw className="size-3.5" />
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="secondary"
                          className="border border-border"
                          onClick={onOpenRemote}
                        >
                          <SlidersHorizontal className="size-3.5" />
                          遥控
                        </Button>
                      </>
                    ) : (
                      <Button
                        type="button"
                        size="sm"
                        disabled={castingId !== null}
                        onClick={() => void handleCast(item)}
                      >
                        {isCastingThis ? (
                          <Loader2 className="size-3.5 animate-spin" />
                        ) : (
                          <Cast className="size-3.5" />
                        )}
                        {isCastingThis ? "投屏中..." : "一键投屏"}
                      </Button>
                    )}
                  </div>
                </div>

                {hasMultiVariants && variants && selectedVariantValue ? (
                  <div className="flex items-center justify-between gap-2 border-t border-border/60 pt-2">
                    <span className="shrink-0 text-[11px] text-muted-foreground">
                      清晰度 ({variants.length} 档)
                      {isDemuxedAudio ? " · 独立音轨" : ""}
                    </span>
                    <div className="w-[172px]">
                      <Select
                        value={selectedVariantValue}
                        disabled={isCastingThis}
                        onValueChange={(val) =>
                          setSelectedVariants((prev) => ({
                            ...prev,
                            [item.id]: val,
                          }))
                        }
                      >
                        <SelectTrigger className="h-7 text-[11px]" aria-label="选择清晰度">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value={MASTER_VARIANT_VALUE}>
                            {isDemuxedAudio ? "自动 · 含独立音轨" : "自动 · 主列表"}
                          </SelectItem>
                          {variants.map((v, idx) => (
                            <SelectItem key={v.url} value={v.url}>
                              {formatVariantLabel(v, idx)}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </div>
                  </div>
                ) : null}
              </CardContent>
            </Card>
          );
        })}
      </div>
    </section>
  );
}
