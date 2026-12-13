import { useEffect, useState } from "react";
import {
  Cast,
  Loader2,
  ShieldCheck,
  SlidersHorizontal,
  Youtube,
} from "lucide-react";
import {
  formatDuration,
  type YouTubePageContext,
  type YouTubeQuality,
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
import { Switch } from "@/components/ui/switch";
import {
  buildQualityOptions,
  normalizeHeights,
} from "@/components/youtubeQualityOptions";
import { useAppStore } from "@/store/useAppStore";

interface YouTubeCastCardProps {
  youtube: YouTubePageContext;
  dedicated?: boolean;
}

export function YouTubeCastCard({
  youtube,
  dedicated = false,
}: YouTubeCastCardProps) {
  const selectedDevice = useAppStore((s) => s.selectedDevice);
  const tabSnapshot = useAppStore((s) => s.tabSnapshot);
  const gatewayOnline = useAppStore((s) => s.gatewayOnline);
  const mockMode = useAppStore((s) => s.mockMode);
  const status = useAppStore((s) => s.status);
  const busyAction = useAppStore((s) => s.busyAction);
  const activeCastJob = useAppStore((s) => s.activeCastJob);
  const youtubeHeightsById = useAppStore((s) => s.youtubeHeightsById);
  const inspectingYouTubeId = useAppStore((s) => s.inspectingYouTubeId);
  const inspectYouTubeQualities = useAppStore((s) => s.inspectYouTubeQualities);
  const castYouTube = useAppStore((s) => s.castYouTube);
  const summonFloatingRemote = useAppStore((s) => s.summonFloatingRemote);

  const [selectedByVideo, setSelectedByVideo] = useState<{
    videoId: string;
    quality: YouTubeQuality;
  } | null>(null);
  const [sponsorblock, setSponsorblock] = useState(true);

  const pageHeights = normalizeHeights(youtube.availableHeights);
  const cachedHeights = youtubeHeightsById[youtube.videoId];
  const detectedHeights =
    pageHeights.length > 0 ? pageHeights : normalizeHeights(cachedHeights);

  const needsBackendInspect =
    pageHeights.length === 0 &&
    cachedHeights === undefined &&
    (gatewayOnline || mockMode);

  useEffect(() => {
    if (!needsBackendInspect) return;
    void inspectYouTubeQualities(youtube.url, youtube.videoId);
  }, [
    needsBackendInspect,
    inspectYouTubeQualities,
    youtube.url,
    youtube.videoId,
  ]);

  const isDetecting =
    detectedHeights.length === 0 &&
    (inspectingYouTubeId === youtube.videoId || needsBackendInspect);

  const qualityOptions = buildQualityOptions(detectedHeights, isDetecting);
  const userChoice =
    selectedByVideo?.videoId === youtube.videoId
      ? selectedByVideo.quality
      : null;
  const quality: YouTubeQuality =
    userChoice && qualityOptions.some((o) => o.value === userChoice)
      ? userChoice
      : (qualityOptions[0]?.value ?? "best");

  function handleQualityChange(next: string) {
    setSelectedByVideo({
      videoId: youtube.videoId,
      quality: next as YouTubeQuality,
    });
  }

  const isBusy = busyAction === "youtube";
  const isAnyCasting =
    activeCastJob?.status === "casting" &&
    (activeCastJob.tabId === undefined ||
      activeCastJob.tabId === tabSnapshot?.tabId ||
      (Boolean(selectedDevice?.location) &&
        activeCastJob.deviceKey === selectedDevice?.location));
  const isCastingThis =
    isBusy ||
    (isAnyCasting &&
      activeCastJob?.kind === "youtube" &&
      activeCastJob?.targetKey === youtube.videoId);
  const isActiveCast =
    status?.media?.source_type === "youtube" &&
    Boolean(status.media.url) &&
    (status.media.url.includes(youtube.videoId) ||
      status.media.upstream_url?.includes(youtube.videoId));

  if (dedicated) {
    return (
      <Card className="overflow-hidden border-red-500/25 bg-gradient-to-b from-red-500/[0.06] via-card to-card">
        <div className="relative aspect-video w-full overflow-hidden bg-muted border-b border-border">
          <img
            src={youtube.thumbnailUrl}
            alt={youtube.title}
            className="h-full w-full object-cover"
          />
          <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/75 via-black/15 to-transparent" />

          <div className="absolute top-2.5 left-2.5 flex items-center gap-1.5">
            <Badge
              variant="destructive"
              className="bg-red-600/95 text-white border-transparent px-2 py-0.5 text-[10px] gap-1 shadow-xs"
            >
              <Youtube className="size-3" />
              YouTube 无广告直投
            </Badge>
            {isCastingThis ? (
              <Badge
                variant="default"
                className="bg-sky-600/95 text-white border-transparent px-2 py-0.5 text-[10px] animate-pulse"
              >
                ● 正在投屏中
              </Badge>
            ) : isActiveCast ? (
              <Badge
                variant="success"
                className="bg-emerald-600/95 text-white border-transparent px-2 py-0.5 text-[10px]"
              >
                ● 正在电视播放
              </Badge>
            ) : null}
          </div>

          {youtube.durationSec ? (
            <span className="absolute right-2.5 bottom-2.5 rounded-md bg-black/80 px-1.5 py-0.5 text-[11px] font-medium text-white tabular-nums">
              {formatDuration(youtube.durationSec)}
            </span>
          ) : null}
        </div>

        <CardContent className="p-3.5 space-y-3">
          <div className="space-y-1">
            <h3 className="line-clamp-2 text-sm font-semibold leading-snug text-foreground">
              {youtube.title}
            </h3>
            {youtube.channel && (
              <p className="truncate text-xs text-muted-foreground">
                {youtube.channel}
              </p>
            )}
          </div>

          <div className="space-y-2 rounded-xl border border-border/80 bg-muted/35 p-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs text-muted-foreground shrink-0">
                投屏画质
              </span>
              <div className="w-[168px]">
                <Select
                  value={quality}
                  onValueChange={handleQualityChange}
                  disabled={isDetecting || isCastingThis}
                >
                  <SelectTrigger className="h-7 text-xs">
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
            </div>

            <div className="flex items-center justify-between gap-2 pt-1.5 border-t border-border/60">
              <label className="flex items-center gap-1.5 text-xs text-muted-foreground cursor-pointer select-none">
                <ShieldCheck className="size-3.5 text-emerald-500" />
                <span>SponsorBlock 自动跳过恰饭</span>
              </label>
              <Switch
                checked={sponsorblock}
                onCheckedChange={setSponsorblock}
                disabled={isCastingThis}
              />
            </div>
          </div>

          <div className="flex items-center gap-2">
            {isActiveCast && !isCastingThis && (
              <Button
                variant="secondary"
                size="lg"
                className="flex-1"
                onClick={() => void summonFloatingRemote()}
              >
                <SlidersHorizontal className="size-4" />
                呼出遥控器
              </Button>
            )}
            <Button
              size="lg"
              className="flex-1"
              disabled={!selectedDevice || isCastingThis || isAnyCasting}
              onClick={() =>
                void castYouTube(youtube.url, youtube.title, quality, sponsorblock)
              }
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

  return (
    <Card className="overflow-hidden border-red-500/25 bg-gradient-to-br from-red-500/[0.06] via-card to-card">
      <CardContent className="p-3 space-y-2.5">
        <div className="flex items-start gap-2.5">
          <div className="relative h-14 w-24 shrink-0 overflow-hidden rounded-lg bg-muted border border-border">
            <img
              src={youtube.thumbnailUrl}
              alt={youtube.title}
              className="h-full w-full object-cover"
            />
            {youtube.durationSec ? (
              <span className="absolute right-1 bottom-1 rounded bg-black/75 px-1 py-0.5 text-[9px] font-medium text-white tabular-nums">
                {formatDuration(youtube.durationSec)}
              </span>
            ) : null}
          </div>

          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge
                variant="destructive"
                className="px-1.5 py-0 text-[10px] gap-1"
              >
                <Youtube className="size-3" />
                YouTube 无广告直投
              </Badge>
              {isCastingThis && (
                <Badge
                  variant="default"
                  className="px-1.5 py-0 text-[10px] animate-pulse"
                >
                  ● 正在投屏中
                </Badge>
              )}
            </div>
            <h3 className="line-clamp-2 text-xs font-semibold leading-snug">
              {youtube.title}
            </h3>
            {youtube.channel && (
              <p className="truncate text-[10px] text-muted-foreground">
                {youtube.channel}
              </p>
            )}
          </div>
        </div>

        <div className="flex items-center justify-between gap-2 pt-0.5">
          <div className="flex items-center gap-2 min-w-0">
            <div className="w-[126px] shrink-0">
              <Select
                value={quality}
                onValueChange={handleQualityChange}
                disabled={isDetecting || isCastingThis}
              >
                <SelectTrigger className="h-7 text-[11px]">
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

            <label className="flex items-center gap-1 text-[11px] text-muted-foreground cursor-pointer select-none shrink-0">
              <Switch
                checked={sponsorblock}
                onCheckedChange={setSponsorblock}
                disabled={isCastingThis}
              />
              <ShieldCheck className="size-3 text-emerald-500" />
              <span>跳过恰饭</span>
            </label>
          </div>

          <Button
            size="sm"
            className="shrink-0"
            disabled={!selectedDevice || isCastingThis || isAnyCasting}
            onClick={() =>
              void castYouTube(youtube.url, youtube.title, quality, sponsorblock)
            }
          >
            {isCastingThis || isAnyCasting ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Cast className="size-3.5" />
            )}
            {isCastingThis
              ? "正在投屏中..."
              : isAnyCasting
                ? "投屏中..."
                : "一键投屏"}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
