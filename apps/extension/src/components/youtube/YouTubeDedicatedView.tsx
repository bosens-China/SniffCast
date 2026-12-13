import type { ReactNode } from "react";
import {
  Cast,
  Loader2,
  ShieldCheck,
  SlidersHorizontal,
  Youtube,
} from "lucide-react";
import { formatDuration, type YouTubePageContext } from "@sniffcast/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";

interface YouTubeDedicatedViewProps {
  youtube: YouTubePageContext;
  sponsorblock: boolean;
  onSponsorblockChange: (val: boolean) => void;
  qualitySelect: ReactNode;
  hasSelectedDevice: boolean;
  isCastingThis: boolean;
  isAnyCasting: boolean;
  isActiveCast: boolean;
  castingStage?: string;
  onCast: () => void;
  onSummonRemote: () => void;
}

export function YouTubeDedicatedView({
  youtube,
  sponsorblock,
  onSponsorblockChange,
  qualitySelect,
  hasSelectedDevice,
  isCastingThis,
  isAnyCasting,
  isActiveCast,
  castingStage,
  onCast,
  onSummonRemote,
}: YouTubeDedicatedViewProps) {
  return (
    <Card className="overflow-hidden border-border bg-card">
      <div className="relative h-36 w-full overflow-hidden border-b border-border bg-muted">
        <img
          src={youtube.thumbnailUrl}
          alt={youtube.title}
          className="h-full w-full object-cover"
        />
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/75 via-black/15 to-black/25" />

        <div className="absolute top-2 left-2.5 flex items-center gap-1.5">
          <Badge
            variant="secondary"
            className="border-white/15 bg-black/75 px-2 py-0.5 text-[10px] text-white gap-1 shadow-xs backdrop-blur-xs"
          >
            <Youtube className="size-3" />
            YouTube 无广告直投
          </Badge>
          {isCastingThis ? (
            <Badge
              variant="secondary"
              className="border-white/15 bg-black/75 px-2 py-0.5 text-[10px] text-white backdrop-blur-xs animate-pulse"
            >
              ● 正在投屏中
            </Badge>
          ) : isActiveCast ? (
            <Badge
              variant="secondary"
              className="border-white/15 bg-black/75 px-2 py-0.5 text-[10px] text-white backdrop-blur-xs"
            >
              <span className="size-1.5 rounded-full bg-emerald-500" />
              正在电视播放
            </Badge>
          ) : null}
        </div>

        {youtube.durationSec ? (
          <span className="absolute right-2.5 bottom-2 rounded-md bg-black/80 px-1.5 py-0.5 text-[11px] font-medium text-white tabular-nums">
            {formatDuration(youtube.durationSec)}
          </span>
        ) : null}
      </div>

      <CardContent className="p-3 space-y-2">
        <div className="space-y-0.5">
          <h3 className="line-clamp-2 text-[13px] font-semibold leading-snug text-foreground">
            {youtube.title}
          </h3>
          {youtube.channel && (
            <p className="truncate text-[11px] text-muted-foreground">
              {youtube.channel}
            </p>
          )}
        </div>

        <div className="space-y-1.5 rounded-xl border border-border/80 bg-muted/35 px-2.5 py-1.5">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs text-muted-foreground shrink-0">
              投屏画质
            </span>
            <div className="w-[164px]">{qualitySelect}</div>
          </div>

          <div className="flex items-center justify-between gap-2 pt-1.5 border-t border-border/60">
            <label className="flex items-center gap-1.5 text-xs text-muted-foreground cursor-pointer select-none">
              <ShieldCheck className="size-3.5 shrink-0 text-muted-foreground" />
              <span>SponsorBlock 自动跳过恰饭</span>
            </label>
            <Switch
              checked={sponsorblock}
              onCheckedChange={onSponsorblockChange}
              disabled={isCastingThis}
            />
          </div>
        </div>

        {isCastingThis && castingStage && (
          <div className="flex items-center gap-1.5 rounded-lg border border-border bg-muted/60 px-2.5 py-1 text-[11px] text-foreground">
            <Loader2 className="size-3 shrink-0 animate-spin" />
            <span className="truncate">{castingStage}</span>
          </div>
        )}

        <div className="flex items-center gap-2">
          {isActiveCast && !isCastingThis && (
            <Button
              variant="secondary"
              size="default"
              className="h-8.5 flex-1"
              onClick={onSummonRemote}
            >
              <SlidersHorizontal className="size-3.5" />
              呼出遥控器
            </Button>
          )}
          <Button
            size="default"
            className="h-8.5 flex-1 text-[13px]"
            disabled={!hasSelectedDevice || isCastingThis || isAnyCasting}
            onClick={onCast}
          >
            {isCastingThis || isAnyCasting ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <Cast className="size-4" />
            )}
            {isCastingThis
              ? "正在投屏中..."
              : isAnyCasting
                ? "投屏任务进行中..."
                : isActiveCast
                  ? "重新投屏"
                  : "一键投屏到电视"}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
