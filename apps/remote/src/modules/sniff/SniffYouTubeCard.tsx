import { useState } from "react";
import {
  formatDuration,
  type PlaybackStatus,
  type YouTubeInspectResponse,
  type YouTubeQuality,
} from "@sniffcast/shared";
import {
  Cast,
  Loader2,
  ShieldCheck,
  SlidersHorizontal,
  Youtube,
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
import { Switch } from "@sniffcast/ui/switch";
import { resolveHistoryPosterSrc } from "@/modules/components/historyHelpers";
import type { RequireDeviceFn } from "@/modules/devices/helpers";
import { remoteApi } from "@/modules/hooks/client";
import { buildYouTubeQualityOptions } from "./helpers";

interface SniffYouTubeCardProps {
  youtube: YouTubeInspectResponse;
  customTitle: string;
  customPoster?: string;
  status: PlaybackStatus | null;
  hasSelectedDevice: boolean;
  onRequireDevice: RequireDeviceFn;
  onCastSuccess: (status: PlaybackStatus) => void;
  onOpenRemote: () => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function SniffYouTubeCard({
  youtube,
  customTitle,
  customPoster,
  status,
  hasSelectedDevice,
  onRequireDevice,
  onCastSuccess,
  onOpenRemote,
  onToast,
}: SniffYouTubeCardProps) {
  const [selectedByVideo, setSelectedByVideo] = useState<{
    videoId: string;
    quality: YouTubeQuality;
  } | null>(null);
  const [sponsorblock, setSponsorblock] = useState(true);
  const [casting, setCasting] = useState(false);
  const [failedThumb, setFailedThumb] = useState<string | null>(null);
  const thumbSrc = resolveHistoryPosterSrc(youtube.thumbnail || customPoster);

  const qualityOptions = buildYouTubeQualityOptions(youtube.available_heights);
  const picked =
    selectedByVideo?.videoId === youtube.video_id
      ? selectedByVideo.quality
      : null;
  const quality: YouTubeQuality =
    picked && qualityOptions.some((opt) => opt.value === picked)
      ? picked
      : (qualityOptions[0]?.value ?? "best");

  const isActiveCast =
    status?.media?.source_type === "youtube" &&
    Boolean(status.media.url) &&
    (status.media.url.includes(youtube.video_id) ||
      Boolean(status.media.upstream_url?.includes(youtube.video_id)));

  const handleCast = async (skipDeviceCheck = false) => {
    if (!skipDeviceCheck && !hasSelectedDevice) {
      onRequireDevice(
        () => { void handleCast(true); },
        customTitle.trim() || youtube.title
      );
      return;
    }
    setCasting(true);
    try {
      const next = await remoteApi.castYouTube({
        url: youtube.url,
        title: customTitle.trim() || youtube.title,
        poster_url: youtube.thumbnail || customPoster || undefined,
        quality,
        sponsorblock,
      });
      onCastSuccess(next);
      onToast("已推送 YouTube 视频至投屏设备");
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setCasting(false);
    }
  };

  return (
    <Card className="overflow-hidden border-border bg-card">
      <CardContent className="space-y-3 p-3.5">
        <div className="flex items-start gap-3">
          <div className="relative h-16 w-28 shrink-0 overflow-hidden rounded-lg border border-border bg-muted">
            {thumbSrc && failedThumb !== thumbSrc ? (
              <img
                src={thumbSrc}
                alt={youtube.title}
                onError={() => setFailedThumb(thumbSrc)}
                className="h-full w-full object-cover"
              />
            ) : null}
            {youtube.duration > 0 ? (
              <span className="absolute right-1 bottom-1 rounded bg-black/75 px-1.5 py-0.5 text-[10px] font-medium text-white tabular-nums">
                {formatDuration(youtube.duration)}
              </span>
            ) : null}
          </div>

          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge variant="secondary" className="gap-1 px-1.5 py-0 text-[10px]">
                <Youtube className="size-3" />
                YouTube 直投
              </Badge>
              {youtube.is_live ? (
                <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
                  直播
                </Badge>
              ) : null}
              {isActiveCast ? (
                <Badge variant="secondary" className="gap-1 px-1.5 py-0 text-[10px]">
                  <span className="size-1.5 rounded-full bg-emerald-500" />
                  播放中
                </Badge>
              ) : null}
            </div>
            <h3
              className="line-clamp-2 text-sm font-semibold leading-snug text-foreground"
              title={youtube.title}
            >
              {youtube.title}
            </h3>
            {youtube.uploader ? (
              <p className="truncate text-xs text-muted-foreground">
                {youtube.uploader}
              </p>
            ) : null}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border/70 pt-2.5">
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="w-[138px]">
              <Select
                value={quality}
                onValueChange={(value) =>
                  setSelectedByVideo({
                    videoId: youtube.video_id,
                    quality: value as YouTubeQuality,
                  })
                }
                disabled={casting}
              >
                <SelectTrigger className="h-8 text-xs" aria-label="选择 YouTube 画质">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {qualityOptions.map((opt) => (
                    <SelectItem key={opt.value} value={opt.value}>
                      {opt.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <label className="flex cursor-pointer items-center gap-1.5 text-xs text-muted-foreground select-none">
              <Switch
                checked={sponsorblock}
                onCheckedChange={setSponsorblock}
                disabled={casting}
              />
              <ShieldCheck className="size-3.5 text-muted-foreground" />
              <span>跳过恰饭</span>
            </label>
          </div>

          <div className="flex items-center gap-1.5">
            {isActiveCast && !casting ? (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                className="border border-border"
                onClick={onOpenRemote}
              >
                <SlidersHorizontal className="size-3.5" />
                遥控
              </Button>
            ) : null}
            <Button
              type="button"
              size="sm"
              disabled={casting}
              onClick={() => void handleCast()}
            >
              {casting ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Cast className="size-3.5" />
              )}
              {casting ? "投屏中..." : isActiveCast ? "重新投屏" : "一键投屏"}
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
