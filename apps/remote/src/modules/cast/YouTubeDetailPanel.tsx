import { useEffect, useState } from "react";
import {
  formatDuration,
  type PlaybackStatus,
  type YouTubeInspectResponse,
  type YouTubeQuality,
} from "@sniffcast/shared";
import {
  AlertTriangle,
  ArrowLeft,
  Cast,
  Clock,
  KeyRound,
  Loader2,
  Play,
  RefreshCw,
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
import type { YouTubeDetailRoute } from "@/modules/routing/routes";
import { buildYouTubeQualityOptions } from "@/modules/sniff/helpers";

interface YouTubeDetailPanelProps {
  route: YouTubeDetailRoute;
  status: PlaybackStatus | null;
  hasSelectedDevice: boolean;
  authBusy: boolean;
  backLabel: string;
  showHomeShortcut: boolean;
  onBack: () => void;
  onBackToFeed: () => void;
  onOpenAuth: (url?: string) => Promise<void>;
  onRequireDevice: RequireDeviceFn;
  onCastSuccess: (status: PlaybackStatus) => void;
  onOpenRemote: () => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function YouTubeDetailPanel({
  route,
  status,
  hasSelectedDevice,
  authBusy,
  backLabel,
  showHomeShortcut,
  onBack,
  onBackToFeed,
  onOpenAuth,
  onRequireDevice,
  onCastSuccess,
  onOpenRemote,
  onToast,
}: YouTubeDetailPanelProps) {
  const [inspecting, setInspecting] = useState(true);
  const [youtube, setYoutube] = useState<YouTubeInspectResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState(0);
  const [selectedQuality, setSelectedQuality] = useState<YouTubeQuality | null>(null);
  const [sponsorblock, setSponsorblock] = useState(true);
  const [casting, setCasting] = useState(false);
  const [failedThumb, setFailedThumb] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setInspecting(true);
    setError(null);
    setYoutube(null);
    setSelectedQuality(null);

    remoteApi
      .inspectYouTube({ url: route.url })
      .then((res) => {
        if (!cancelled) setYoutube(res);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : String(err));
        }
      })
      .finally(() => {
        if (!cancelled) setInspecting(false);
      });

    return () => {
      cancelled = true;
    };
  }, [route.url, reloadTick]);

  const title = youtube?.title || route.title || "YouTube 视频";
  const channel = youtube?.uploader || route.channel || "";
  const durationSec = youtube?.duration || route.durationSec || 0;
  const thumbSrc = resolveHistoryPosterSrc(youtube?.thumbnail || route.posterUrl);
  const qualityOptions = buildYouTubeQualityOptions(youtube?.available_heights);
  const quality: YouTubeQuality =
    selectedQuality && qualityOptions.some((opt) => opt.value === selectedQuality)
      ? selectedQuality
      : (qualityOptions[0]?.value ?? "best");
  const topQualityLabel = qualityOptions[0]?.label || "";

  const isActiveCast = Boolean(
    youtube?.video_id &&
      status?.media?.source_type === "youtube" &&
      status.media.url &&
      (status.media.url.includes(youtube.video_id) ||
        status.media.upstream_url?.includes(youtube.video_id))
  );

  const handleCast = async (skipDeviceCheck = false) => {
    if (!skipDeviceCheck && !hasSelectedDevice) {
      onRequireDevice(() => { void handleCast(true); }, title);
      return;
    }
    setCasting(true);
    try {
      const next = await remoteApi.castYouTube({
        url: youtube?.url || route.url,
        title,
        poster_url: youtube?.thumbnail || route.posterUrl || undefined,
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
    <section className="flex flex-col gap-3.5">
      <div className="flex items-center justify-between gap-2">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-9 px-2.5 text-xs sm:h-8"
          onClick={onBack}
        >
          <ArrowLeft className="size-3.5" />
          {backLabel}
        </Button>

        {showHomeShortcut ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-9 px-2.5 text-xs text-muted-foreground sm:h-8"
            onClick={onBackToFeed}
          >
            回首页
          </Button>
        ) : null}
      </div>

      <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-[320px_minmax(0,1fr)] lg:items-start lg:gap-5 xl:grid-cols-[360px_minmax(0,1fr)]">
        <div className="lg:sticky lg:top-20">
          <Card className="border-border bg-card">
            <CardContent className="flex flex-col gap-3.5 p-3.5 sm:p-4">
              <div className="relative aspect-video w-full overflow-hidden rounded-xl border border-border/70 bg-muted">
                {thumbSrc && failedThumb !== thumbSrc ? (
                  <img
                    src={thumbSrc}
                    alt={title}
                    onError={() => setFailedThumb(thumbSrc)}
                    className="h-full w-full object-cover"
                  />
                ) : (
                  <div className="flex h-full w-full items-center justify-center text-muted-foreground/60">
                    <Play className="size-8" />
                  </div>
                )}
                {durationSec > 0 ? (
                  <span className="absolute right-2 bottom-2 rounded-md bg-black/75 px-1.5 py-0.5 text-[11px] font-medium text-white tabular-nums backdrop-blur-xs">
                    {formatDuration(durationSec)}
                  </span>
                ) : null}
              </div>

              <div className="min-w-0 space-y-2">
                <h2 className="text-base leading-snug font-semibold text-foreground sm:text-lg">
                  {title}
                </h2>

                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge variant="secondary" className="gap-1 px-1.5 py-0 text-[11px]">
                    <Youtube className="size-3" />
                    YouTube
                  </Badge>
                  {youtube?.is_live ? (
                    <Badge variant="outline" className="px-1.5 py-0 text-[11px]">
                      直播
                    </Badge>
                  ) : null}
                  {durationSec > 0 ? (
                    <Badge variant="outline" className="gap-1 px-1.5 py-0 text-[11px] tabular-nums">
                      <Clock className="size-2.5" />
                      {formatDuration(durationSec)}
                    </Badge>
                  ) : null}
                  {isActiveCast ? (
                    <Badge variant="secondary" className="gap-1 px-1.5 py-0 text-[11px]">
                      <span className="size-1.5 rounded-full bg-emerald-500" />
                      播放中
                    </Badge>
                  ) : null}
                </div>

                {channel ? (
                  <p className="truncate text-xs text-muted-foreground">{channel}</p>
                ) : null}
              </div>
            </CardContent>
          </Card>
        </div>

        <div className="flex min-w-0 flex-col gap-3.5">
          {inspecting ? (
            <Card className="border-border bg-card">
              <CardContent className="flex items-center justify-center gap-2 py-8 text-xs text-muted-foreground">
                <Loader2 className="size-4 animate-spin text-foreground" />
                <span>正在加载视频信息与可用画质...</span>
              </CardContent>
            </Card>
          ) : error ? (
            <Card className="border-destructive/35 bg-destructive/5">
              <CardContent className="flex flex-col items-center gap-2.5 py-6 text-center">
                <AlertTriangle className="size-5 text-destructive" />
                <p className="max-w-md break-words text-xs text-destructive">{error}</p>
                <div className="flex flex-wrap items-center justify-center gap-2 pt-0.5">
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    onClick={() => setReloadTick((prev) => prev + 1)}
                  >
                    <RefreshCw className="size-3.5" />
                    重试加载
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={authBusy}
                    onClick={() => void onOpenAuth(route.url)}
                  >
                    <KeyRound className="size-3.5" />
                    在电脑打开登录窗口
                  </Button>
                </div>
              </CardContent>
            </Card>
          ) : (
            <Card className="border-border bg-card">
              <CardContent className="space-y-3.5 p-3.5 sm:p-4">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                    <Play className="size-3.5 text-foreground" />
                    <span>在线投屏 · YouTube</span>
                  </div>
                  {topQualityLabel ? (
                    <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">
                      最高 {topQualityLabel}
                    </Badge>
                  ) : null}
                </div>

                <div className="space-y-3 rounded-xl border border-border bg-muted/35 p-3">
                  <div className="flex flex-col gap-1.5 sm:flex-row sm:items-center sm:justify-between sm:gap-3">
                    <label htmlFor="yt-detail-quality" className="text-xs font-medium text-foreground">
                      画质偏好
                    </label>
                    <div className="w-full sm:w-44">
                      <Select
                        value={quality}
                        onValueChange={(value) => setSelectedQuality(value as YouTubeQuality)}
                        disabled={casting}
                      >
                        <SelectTrigger id="yt-detail-quality" className="h-9 text-xs" aria-label="选择 YouTube 画质">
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

                  <div className="flex items-center justify-between gap-3 border-t border-border/70 pt-3">
                    <div className="flex min-w-0 items-center gap-2">
                      <ShieldCheck className="size-4 shrink-0 text-muted-foreground" />
                      <div className="min-w-0">
                        <p className="text-xs font-medium text-foreground">跳过片头与推广片段</p>
                        <p className="text-[11px] text-muted-foreground">
                          启用 SponsorBlock 自动跳过恰饭与赞助段落
                        </p>
                      </div>
                    </div>
                    <Switch
                      className="shrink-0"
                      checked={sponsorblock}
                      onCheckedChange={setSponsorblock}
                      disabled={casting}
                    />
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-end gap-2">
                  {isActiveCast && !casting ? (
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      className="h-10 border border-border px-4 text-xs sm:h-9"
                      onClick={onOpenRemote}
                    >
                      <SlidersHorizontal className="size-3.5" />
                      遥控
                    </Button>
                  ) : null}
                  <Button
                    type="button"
                    size="sm"
                    className="h-10 w-full px-5 text-xs font-semibold sm:h-9 sm:w-auto"
                    disabled={casting}
                    onClick={() => void handleCast()}
                  >
                    {casting ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <Cast className="size-3.5" />
                    )}
                    {casting ? "解析投屏中..." : isActiveCast ? "重新投屏" : "一键投屏"}
                  </Button>
                </div>
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </section>
  );
}
