import { useState } from "react";
import {
  formatBytes,
  formatDuration,
  formatHeightLabel,
  formatStreamHealthLine,
  type PlaybackStatus,
} from "@sniffcast/shared";
import {
  Activity,
  AlertTriangle,
  Disc3,
  Download,
  Pause,
  Play,
  Square,
  Volume2,
  VolumeX,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Slider } from "@/components/ui/slider";
import { cn } from "@/lib/utils";
import { remoteApi } from "../client";

interface NowPlayingCardProps {
  status: PlaybackStatus | null;
  onStatusUpdated: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

const RELATIVE_SEEKS = [-60, -30, -10, 10, 30, 60] as const;

function getStateDotClass(state: string): string {
  if (state === "PLAYING") return "bg-emerald-500";
  if (state === "PAUSED_PLAYBACK") return "bg-amber-500";
  if (state === "TRANSITIONING") return "bg-foreground/70";
  return "bg-muted-foreground";
}

export function NowPlayingCard({
  status,
  onStatusUpdated,
  onToast,
}: NowPlayingCardProps) {
  const [seekDraft, setSeekDraft] = useState<number | null>(null);
  const [volDraft, setVolDraft] = useState<number | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);

  const transportState = status?.transport_state || "IDLE";
  const duration = Math.max(0, Math.floor(Number(status?.duration) || 0));
  const position = Math.max(0, Math.floor(Number(status?.position) || 0));
  const sliderMax = duration > 0 ? duration : 100;
  const clampedPos = duration > 0 ? Math.min(position, duration) : 0;
  const displayPos = seekDraft !== null ? seekDraft : clampedPos;

  const volume = Math.min(100, Math.max(0, Math.round(Number(status?.volume) || 0)));
  const displayVol = volDraft !== null ? volDraft : volume;
  const muted = Boolean(status?.muted);

  const title = status?.media?.title?.trim() || "等待投屏...";
  const mediaUrl = status?.media?.url?.trim() || "";
  const sourceType = status?.media?.source_type?.trim() || "";
  const streamHealth = status?.stream_health ?? null;
  const magnetStats = status?.magnet_stats ?? null;

  const runAction = async (
    key: string,
    fn: () => Promise<PlaybackStatus>
  ) => {
    setBusyAction(key);
    try {
      const next = await fn();
      onStatusUpdated(next);
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setBusyAction(null);
    }
  };

  const handleSeekCommit = async (values: number[]) => {
    const targetSec = values[0] ?? 0;
    setSeekDraft(null);
    await runAction("seek", () => remoteApi.seek(targetSec));
  };

  const handleVolumeCommit = async (values: number[]) => {
    const targetVol = values[0] ?? 0;
    setVolDraft(null);
    await runAction("volume", () => remoteApi.setVolume(targetVol));
  };

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
          <Disc3 className="size-4 text-primary" />
          <span>正在播放 &amp; 沙发遥控</span>
        </div>
        <div className="flex items-center gap-1.5">
          {sourceType && mediaUrl && (
            <Badge variant="outline" className="uppercase">
              {sourceType}
            </Badge>
          )}
          <Badge variant="secondary">
            <span
              className={cn(
                "size-1.5 rounded-full",
                getStateDotClass(transportState)
              )}
            />
            {transportState}
          </Badge>
        </div>
      </CardHeader>

      <CardContent className="flex flex-col gap-3.5">
        <div className="min-w-0">
          <div className="text-sm font-semibold leading-snug break-words text-foreground">
            {title}
          </div>
          {status?.error ? (
            <div className="mt-1 flex items-start gap-1.5 rounded-lg border border-destructive/30 bg-destructive/10 px-2.5 py-1.5 text-xs text-destructive">
              <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
              <span className="break-words">{status.error}</span>
            </div>
          ) : (
            <div className="mt-1 truncate text-xs text-muted-foreground">
              {mediaUrl || "粘贴直链或点击下方「测试投屏」验证电视投屏播放"}
            </div>
          )}
        </div>

        {streamHealth && (
          <div className="flex flex-col gap-1 rounded-lg border border-border bg-muted/50 px-2.5 py-2 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-1.5">
              <span className="inline-flex items-center gap-1.5 font-medium text-foreground">
                <Activity className="size-3.5 text-primary" />
                YouTube 流状态
              </span>
              <div className="flex items-center gap-1.5">
                {streamHealth.height ? (
                  <Badge variant="secondary">
                    {formatHeightLabel(streamHealth.height)}
                  </Badge>
                ) : null}
                <Badge
                  variant={
                    streamHealth.status === "interrupted"
                      ? "destructive"
                      : "secondary"
                  }
                >
                  <span
                    className={cn(
                      "size-1.5 rounded-full",
                      streamHealth.status === "healthy"
                        ? "bg-emerald-500"
                        : streamHealth.status === "interrupted"
                          ? "bg-destructive"
                          : "bg-amber-500"
                    )}
                  />
                  {streamHealth.route === "proxy" ? "代理" : "直连"} ·{" "}
                  {streamHealth.status}
                </Badge>
              </div>
            </div>
            <div className="text-[11px] text-muted-foreground tabular-nums">
              {formatStreamHealthLine(streamHealth)}
            </div>
            {streamHealth.hint && (
              <div className="text-[11px] text-amber-600 dark:text-amber-400">
                {streamHealth.hint}
              </div>
            )}
          </div>
        )}

        {magnetStats && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-muted/50 px-2.5 py-2 text-xs">
            <span className="inline-flex items-center gap-1.5 font-medium text-foreground">
              <Download className="size-3.5 text-primary" />
              磁力引擎实时状态
            </span>
            <span className="text-[11px] text-muted-foreground tabular-nums">
              {formatBytes(magnetStats.downloadSpeedBytes) || "0 B"}/s · Peers{" "}
              {magnetStats.peers} · 预加载 {magnetStats.preloadPercent}%
            </span>
          </div>
        )}

        <div className="flex flex-col gap-1.5 pt-0.5">
          <Slider
            aria-label="播放进度"
            min={0}
            max={sliderMax}
            step={1}
            value={[displayPos]}
            disabled={duration <= 0}
            onValueChange={(vals) => setSeekDraft(vals[0] ?? 0)}
            onValueCommit={(vals) => {
              void handleSeekCommit(vals);
            }}
          />
          <div className="flex items-center justify-between text-[11px] text-muted-foreground tabular-nums">
            <span>{formatDuration(displayPos)}</span>
            <span>{formatDuration(duration)}</span>
          </div>
        </div>

        <div className="grid grid-cols-3 gap-2">
          <Button
            type="button"
            variant="secondary"
            size="lg"
            disabled={busyAction === "pause"}
            onClick={() => void runAction("pause", () => remoteApi.pause())}
          >
            <Pause className="size-4" />
            暂停
          </Button>
          <Button
            type="button"
            variant="default"
            size="lg"
            disabled={busyAction === "play"}
            onClick={() => void runAction("play", () => remoteApi.play())}
          >
            <Play className="size-4" />
            播放 / 继续
          </Button>
          <Button
            type="button"
            variant="destructive"
            size="lg"
            disabled={busyAction === "stop"}
            onClick={() => void runAction("stop", () => remoteApi.stop())}
          >
            <Square className="size-3.5" />
            停止
          </Button>
        </div>

        <div className="grid grid-cols-3 gap-1.5 sm:grid-cols-6">
          {RELATIVE_SEEKS.map((delta) => {
            const label = delta > 0 ? `+${delta}s` : `${delta}s`;
            return (
              <Button
                key={delta}
                type="button"
                variant="outline"
                size="sm"
                data-delta={delta}
                className="tabular-nums"
                disabled={busyAction === `rel_${delta}`}
                onClick={() =>
                  void runAction(`rel_${delta}`, () =>
                    remoteApi.seekRelative(delta)
                  )
                }
              >
                {label}
              </Button>
            );
          })}
        </div>

        <div className="flex items-center gap-2.5 border-t border-border pt-2.5">
          <Button
            type="button"
            variant={muted ? "destructive" : "outline"}
            size="icon-sm"
            aria-label={muted ? "取消静音" : "静音"}
            title={muted ? "取消静音" : "静音"}
            disabled={busyAction === "mute"}
            onClick={() =>
              void runAction("mute", () => remoteApi.setMute(!muted))
            }
          >
            {muted ? (
              <VolumeX className="size-3.5" />
            ) : (
              <Volume2 className="size-3.5" />
            )}
          </Button>
          <Slider
            aria-label="电视音量"
            min={0}
            max={100}
            step={1}
            value={[displayVol]}
            onValueChange={(vals) => setVolDraft(vals[0] ?? 0)}
            onValueCommit={(vals) => {
              void handleVolumeCommit(vals);
            }}
            className="flex-1"
          />
          <span className="w-10 text-right text-xs text-muted-foreground tabular-nums">
            {displayVol}%
          </span>
        </div>
      </CardContent>
    </Card>
  );
}
