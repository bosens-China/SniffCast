import {
  Cast,
  Check,
  Copy,
  Loader2,
  RotateCw,
  Shield,
  SlidersHorizontal,
} from "lucide-react";
import {
  formatBytes,
  formatDuration,
  formatHeightLabel,
  getHostname,
  type MediaVariant,
  type PlaybackStatus,
  type SniffedMedia,
} from "@sniffcast/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

export const MASTER_VARIANT_VALUE = "__master__";

function formatBadgeLabel(item: SniffedMedia): string {
  switch (item.format) {
    case "hls":
      return "HLS · m3u8";
    case "mp4":
      return "MP4";
    case "mkv":
      return "MKV";
    case "flv":
      return "FLV";
    case "dash":
      return "DASH";
    default:
      return "VIDEO";
  }
}

export function hasSeparateAudioRendition(manifestText?: string): boolean {
  if (!manifestText) return false;
  return /#EXT-X-MEDIA:[^\r\n]*TYPE=AUDIO/i.test(manifestText);
}

function resolveVariantHeight(variant: MediaVariant): number | undefined {
  if (typeof variant.height === "number" && variant.height > 0) {
    return variant.height;
  }
  if (variant.resolution) {
    const match = variant.resolution.match(/(\d+)\s*[xX×]\s*(\d+)/);
    if (match) {
      const h = Number(match[2]);
      if (Number.isFinite(h) && h > 0) return h;
    }
  }
  return undefined;
}

function formatVariantLabel(variant: MediaVariant, index: number): string {
  const height = resolveVariantHeight(variant);
  const tier = height ? formatHeightLabel(height) : "";

  if (tier && variant.resolution) return `${tier} · ${variant.resolution}`;
  if (variant.resolution) return variant.resolution;
  if (tier) return tier;
  if (variant.bandwidth && variant.bandwidth > 0) {
    return `${(variant.bandwidth / 1_000_000).toFixed(1)} Mbps`;
  }
  return `清晰度 ${index + 1}`;
}

export interface SniffMediaCardProps {
  item: SniffedMedia;
  status: PlaybackStatus | null;
  hasSelectedDevice: boolean;
  isCastingThis: boolean;
  isAnyCasting: boolean;
  copied: boolean;
  selectedVariantValue: string | null;
  onSelectVariant: (val: string) => void;
  onCopy: () => void;
  onCast: () => void;
  onSummonRemote: () => void;
}

export function SniffMediaCard({
  item,
  status,
  hasSelectedDevice,
  isCastingThis,
  isAnyCasting,
  copied,
  selectedVariantValue,
  onSelectVariant,
  onCopy,
  onCast,
  onSummonRemote,
}: SniffMediaCardProps) {
  const variants = item.variants;
  const hasMultiVariants = Boolean(variants && variants.length > 1);
  const isDemuxedAudio = hasSeparateAudioRendition(item.manifestText);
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
  const activeLabel =
    status?.transport_state === "PLAYING"
      ? "正在播放"
      : status?.transport_state === "PAUSED_PLAYBACK"
        ? "已暂停"
        : status?.transport_state === "TRANSITIONING"
          ? "缓冲中"
          : "已投屏";

  return (
    <Card
      className={
        isCastingThis
          ? "border-foreground/35 bg-muted/45 transition-colors"
          : isActiveCast
            ? "border-foreground/30 bg-card transition-colors"
            : "transition-colors hover:border-foreground/25"
      }
    >
      <CardContent className="p-2.5 space-y-1.5">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex flex-wrap items-center gap-1">
              {isCastingThis ? (
                <Badge variant="default" className="px-1.5 py-0 animate-pulse">
                  ● 正在投屏中
                </Badge>
              ) : isActiveCast ? (
                <Badge variant="secondary" className="px-1.5 py-0">
                  <span className="size-1.5 rounded-full bg-emerald-500" />
                  {activeLabel}
                </Badge>
              ) : null}
              <Badge variant="secondary" className="px-1.5 py-0">
                {formatBadgeLabel(item)}
              </Badge>
              {item.sourceKind === "blob_resolved" && (
                <Badge variant="outline" className="px-1.5 py-0">
                  blob 源已还原
                </Badge>
              )}
              {item.hasAntiLeech && (
                <Badge variant="outline" className="px-1.5 py-0">
                  <Shield className="size-2.5" />
                  防盗链反代
                </Badge>
              )}
              {!hasMultiVariants && item.resolution && (
                <Badge variant="outline" className="px-1.5 py-0">
                  {item.resolution}
                </Badge>
              )}
            </div>
            <p className="truncate text-xs font-medium text-foreground">
              {item.title}
            </p>
            <div className="flex items-center gap-2 text-[10px] text-muted-foreground">
              <span className="truncate">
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

          <div className="flex items-center gap-1 shrink-0 pt-0.5">
            <Button
              variant="ghost"
              size="icon-sm"
              onClick={onCopy}
              title="复制视频地址"
            >
              {copied ? (
                <Check className="size-3.5 text-emerald-500" />
              ) : (
                <Copy className="size-3.5" />
              )}
            </Button>
            {isActiveCast && !isCastingThis ? (
              <>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  disabled={!hasSelectedDevice || isAnyCasting}
                  onClick={onCast}
                  title="重新投屏此流"
                >
                  <RotateCw className="size-3.5" />
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  className="border border-border"
                  onClick={onSummonRemote}
                >
                  <SlidersHorizontal className="size-3.5" />
                  呼出遥控
                </Button>
              </>
            ) : (
              <Button
                size="sm"
                disabled={!hasSelectedDevice || isCastingThis || isAnyCasting}
                onClick={onCast}
              >
                {isCastingThis || isAnyCasting ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Cast className="size-3.5" />
                )}
                {isCastingThis ? "投屏中..." : "一键投屏"}
              </Button>
            )}
          </div>
        </div>

        {hasMultiVariants && variants && selectedVariantValue && (
          <div
            className="flex items-center justify-between gap-2 pt-1.5 border-t border-border/60"
            title={
              isDemuxedAudio
                ? "检测到独立音轨，默认保留主列表以确保投屏设备正常出声"
                : undefined
            }
          >
            <span className="text-[11px] text-muted-foreground shrink-0">
              清晰度 ({variants.length} 档)
              {isDemuxedAudio ? " · 独立音轨" : ""}
            </span>
            <div className="w-[168px]">
              <Select
                value={selectedVariantValue}
                disabled={isCastingThis}
                onValueChange={onSelectVariant}
              >
                <SelectTrigger className="h-7 text-[11px]">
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
        )}
      </CardContent>
    </Card>
  );
}
