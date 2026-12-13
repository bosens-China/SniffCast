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
  normalizeHeights,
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
import { isCastJobBlockingTab } from "@/store/storeHelpers";
import { useAppStore } from "@/store/useAppStore";
import { YouTubeDedicatedView } from "./YouTubeDedicatedView";
import { buildQualityOptions } from "./youtubeQualityOptions";

interface YouTubeCastCardProps {
  youtube: YouTubePageContext;
  dedicated?: boolean;
  onReturnDedicated?: () => void;
}

export function YouTubeCastCard({
  youtube,
  dedicated = false,
  onReturnDedicated,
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
  const isAnyCasting = isCastJobBlockingTab(
    activeCastJob,
    tabSnapshot?.tabId,
    selectedDevice?.location
  );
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

  function renderQualitySelect(triggerClassName: string) {
    return (
      <Select
        value={quality}
        onValueChange={handleQualityChange}
        disabled={isDetecting || isCastingThis}
      >
        <SelectTrigger className={triggerClassName}>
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
    );
  }

  if (dedicated) {
    return (
      <YouTubeDedicatedView
        youtube={youtube}
        sponsorblock={sponsorblock}
        onSponsorblockChange={setSponsorblock}
        qualitySelect={renderQualitySelect("h-7 text-xs")}
        hasSelectedDevice={Boolean(selectedDevice)}
        isCastingThis={isCastingThis}
        isAnyCasting={isAnyCasting}
        isActiveCast={Boolean(isActiveCast)}
        castingStage={activeCastJob?.stage}
        onCast={() =>
          void castYouTube(youtube.url, youtube.title, quality, sponsorblock)
        }
        onSummonRemote={() => void summonFloatingRemote()}
      />
    );
  }

  return (
    <Card className="overflow-hidden border-border bg-card">
      <CardContent className="p-2.5 space-y-2">
        <div className="flex items-start gap-2.5">
          <div className="relative h-12 w-21 shrink-0 overflow-hidden rounded-md bg-muted border border-border">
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

          <div className="min-w-0 flex-1 space-y-0.5">
            <div className="flex items-center justify-between gap-1.5">
              <div className="flex items-center gap-1 min-w-0">
                <Badge
                  variant="secondary"
                  className="px-1.5 py-0 text-[10px] gap-1"
                >
                  <Youtube className="size-3" />
                  YouTube 直投
                </Badge>
                {isCastingThis ? (
                  <Badge
                    variant="default"
                    className="px-1.5 py-0 text-[10px] animate-pulse"
                  >
                    ● 投屏中
                  </Badge>
                ) : isActiveCast ? (
                  <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">
                    <span className="size-1.5 rounded-full bg-emerald-500" />
                    播放中
                  </Badge>
                ) : null}
              </div>
              {onReturnDedicated && (
                <button
                  type="button"
                  onClick={onReturnDedicated}
                  className="shrink-0 text-[11px] font-medium text-primary hover:underline cursor-pointer"
                >
                  专属模式
                </button>
              )}
            </div>
            <h3
              className="line-clamp-1 text-xs font-semibold leading-snug"
              title={youtube.title}
            >
              {youtube.title}
            </h3>
            {youtube.channel && (
              <p className="truncate text-[10px] text-muted-foreground">
                {youtube.channel}
              </p>
            )}
          </div>
        </div>

        <div className="flex items-center justify-between gap-1.5">
          <div className="flex items-center gap-1.5 min-w-0">
            <div className="w-[118px] shrink-0">
              {renderQualitySelect("h-7 text-[11px]")}
            </div>

            <label className="flex items-center gap-1 text-[11px] text-muted-foreground cursor-pointer select-none shrink-0">
              <Switch
                checked={sponsorblock}
                onCheckedChange={setSponsorblock}
                disabled={isCastingThis}
              />
              <ShieldCheck className="size-3 text-muted-foreground" />
              <span>跳过恰饭</span>
            </label>
          </div>

          <div className="flex items-center gap-1 shrink-0">
            {isActiveCast && !isCastingThis && (
              <Button
                variant="secondary"
                size="icon-sm"
                onClick={() => void summonFloatingRemote()}
                title="呼出遥控器"
              >
                <SlidersHorizontal className="size-3.5" />
              </Button>
            )}
            <Button
              size="sm"
              className="h-7 px-2.5 shrink-0"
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
                ? "投屏中..."
                : isAnyCasting
                  ? "忙碌中..."
                  : isActiveCast
                    ? "重投"
                    : "一键投屏"}
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
