import { useState } from "react";
import {
  formatBytes,
  formatDuration,
  type DlnaDevice,
  type PlaybackStatus,
} from "@sniffcast/shared";
import {
  Activity,
  AlertTriangle,
  ChevronDown,
  Maximize2,
  Pause,
  Play,
  Square,
  Tv,
  Volume1,
  Volume2,
  VolumeX,
} from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent, CardHeader } from "@sniffcast/ui/card";
import { Slider } from "@sniffcast/ui/slider";
import { cn } from "@sniffcast/ui/utils";
import { remoteApi } from "@/modules/hooks/client";
import { triggerHaptic } from "@/modules/pwa/helpers";
import type { ScreenWakeLockState } from "@/modules/pwa/useScreenWakeLock";
import { resolvePlaybackBadgeInfo } from "@/modules/sniff/helpers";
import { WakeLockToggleButton } from "./PwaStatusBar";
import { RemoteYouTubeStreamStatus } from "./RemoteYouTubeStreamStatus";

interface CompactRemoteCardProps {
  status: PlaybackStatus | null;
  selectedDevice: DlnaDevice | null;
  wsConnected: boolean;
  wakeLock?: ScreenWakeLockState;
  onStatusUpdated: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
  onEnterFocusMode?: () => void;
  onCollapse?: () => void;
  className?: string;
}

export function CompactRemoteCard({
  status,
  selectedDevice,
  wsConnected,
  wakeLock,
  onStatusUpdated,
  onToast,
  onEnterFocusMode,
  onCollapse,
  className,
}: CompactRemoteCardProps) {
  const [seekDraft, setSeekDraft] = useState<number | null>(null);
  const [volDraft, setVolDraft] = useState<number | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);

  const transportState = status?.transport_state;
  const isPlaying = transportState === "PLAYING";
  const badge = resolvePlaybackBadgeInfo(transportState, wsConnected);
  const tvName =
    status?.device?.name || selectedDevice?.name || "未连接投屏设备";

  const duration = Math.max(0, Math.floor(Number(status?.duration) || 0));
  const position = Math.max(0, Math.floor(Number(status?.position) || 0));
  const sliderMax = duration > 0 ? duration : 100;
  const clampedPos = duration > 0 ? Math.min(position, duration) : 0;
  const displayPos = seekDraft !== null ? seekDraft : clampedPos;

  const volume = Math.min(
    100,
    Math.max(0, Math.round(Number(status?.volume) || 0))
  );
  const displayVol = volDraft !== null ? volDraft : volume;
  const muted = Boolean(status?.muted);

  const mediaTitle = status?.media?.title?.trim() || "等待投屏播放...";
  const streamHealth = status?.stream_health ?? null;
  const magnetStats = status?.magnet_stats ?? null;
  const controlsDisabled = !selectedDevice && !status?.device;

  const runAction = async (
    key: string,
    fn: () => Promise<PlaybackStatus>
  ) => {
    triggerHaptic(10);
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

  return (
    <Card
      className={cn(
        "flex flex-col overflow-hidden rounded-2xl border-border bg-card text-card-foreground shadow-sm",
        className
      )}
    >
      <CardHeader className="border-b border-border px-3 py-2.5">
        <div className="flex min-w-0 flex-1 items-center gap-1.5">
          <Badge
            variant="secondary"
            className="max-w-[160px] gap-1 px-2 py-0.5 text-[11px] font-semibold"
            title={tvName}
          >
            <Tv className="size-3 shrink-0" />
            <span className="truncate">{tvName}</span>
          </Badge>
          <Badge
            variant={badge.badgeVariant}
            className="shrink-0 gap-1.5 px-2 py-0.5 text-[10px] font-semibold"
          >
            <span
              className={cn("size-1.5 shrink-0 rounded-full", badge.dotClass)}
            />
            <span>{badge.label}</span>
          </Badge>
        </div>

        <div className="flex shrink-0 items-center gap-1 select-none">
          <WakeLockToggleButton
            wakeLock={wakeLock}
            onToast={onToast}
            variant="compact-icon"
          />

          {onEnterFocusMode ? (
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              className="size-7 shrink-0 rounded-lg text-muted-foreground hover:text-foreground"
              onClick={() => {
                triggerHaptic(8);
                onEnterFocusMode();
              }}
              title="进入专注遥控模式"
              aria-label="进入专注遥控模式"
            >
              <Maximize2 className="size-3.5" />
            </Button>
          ) : null}

          {onCollapse ? (
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              className="size-7 shrink-0 rounded-lg text-muted-foreground hover:text-foreground"
              onClick={onCollapse}
              title="收起遥控器"
              aria-label="收起遥控器"
            >
              <ChevronDown className="size-4" />
            </Button>
          ) : null}
        </div>
      </CardHeader>

      <CardContent className="flex flex-col gap-3 px-3.5 pt-3 pb-3.5">
        <div className="flex min-w-0 flex-col gap-1.5">
          <div
            className="truncate text-[13px] leading-snug font-semibold text-foreground"
            title={mediaTitle}
          >
            {mediaTitle}
          </div>

          {status?.error ? (
            <div className="flex items-start gap-1.5 rounded-lg border border-destructive/30 bg-destructive/10 px-2.5 py-1.5 text-xs text-destructive">
              <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
              <span className="break-words">{status.error}</span>
            </div>
          ) : null}

          {magnetStats ? (
            <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-border bg-muted/45 px-2.5 py-1.5 text-[11px] font-medium text-muted-foreground tabular-nums">
              <Activity className="size-3 shrink-0 text-emerald-500" />
              <span>
                {formatBytes(magnetStats.downloadSpeedBytes) || "0 B"}/s
              </span>
              <span>· {magnetStats.peers} peers</span>
              <span>· 预加载 {magnetStats.preloadPercent}%</span>
            </div>
          ) : streamHealth ? (
            <RemoteYouTubeStreamStatus
              key={streamHealth.session_id || "yt-health"}
              health={streamHealth}
              upstreamUrl={status?.media?.upstream_url}
              mediaTitle={status?.media?.title}
              online={wsConnected || Boolean(status?.connected)}
              transitioning={transportState === "TRANSITIONING"}
              onStatusUpdated={onStatusUpdated}
              onToast={onToast}
            />
          ) : null}
        </div>

        <div className="flex flex-col gap-1.5 select-none">
          <Slider
            aria-label="播放进度"
            min={0}
            max={sliderMax}
            step={1}
            value={[duration > 0 ? displayPos : 0]}
            disabled={controlsDisabled || duration <= 0}
            onValueChange={(vals) => setSeekDraft(vals[0] ?? 0)}
            onValueCommit={(vals) => {
              const target = vals[0] ?? 0;
              setSeekDraft(null);
              void runAction("seek", () => remoteApi.seek(target));
            }}
            className="h-5 data-[disabled]:cursor-not-allowed data-[disabled]:opacity-45"
          />
          <div className="flex items-center justify-between text-[11px] font-medium text-muted-foreground tabular-nums">
            <span
              className={cn(
                seekDraft !== null && "font-semibold text-foreground"
              )}
            >
              {formatDuration(displayPos)}
            </span>
            <span>{duration > 0 ? formatDuration(duration) : "--:--"}</span>
          </div>
        </div>

        <div className="flex items-center justify-between gap-1.5 select-none">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            className="h-8 min-w-10 rounded-lg px-2 text-[11px] font-semibold tabular-nums"
            disabled={controlsDisabled || busyAction === "rel_-30"}
            onClick={() =>
              void runAction("rel_-30", () => remoteApi.seekRelative(-30))
            }
            title="后退 30 秒"
          >
            -30s
          </Button>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            className="h-8 min-w-10 rounded-lg px-2 text-[11px] font-semibold tabular-nums"
            disabled={controlsDisabled || busyAction === "rel_-10"}
            onClick={() =>
              void runAction("rel_-10", () => remoteApi.seekRelative(-10))
            }
            title="后退 10 秒"
          >
            -10s
          </Button>
          <Button
            type="button"
            variant="default"
            size="icon"
            className="size-10 rounded-full shadow-sm active:scale-95"
            disabled={controlsDisabled || busyAction === "toggle"}
            onClick={() =>
              void runAction("toggle", () =>
                isPlaying ? remoteApi.pause() : remoteApi.play()
              )
            }
            title={isPlaying ? "暂停" : "播放"}
            aria-label={isPlaying ? "暂停" : "播放"}
          >
            {isPlaying ? (
              <Pause className="size-4 fill-current" />
            ) : (
              <Play className="ml-0.5 size-4 fill-current" />
            )}
          </Button>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            className="h-8 min-w-10 rounded-lg px-2 text-[11px] font-semibold tabular-nums"
            disabled={controlsDisabled || busyAction === "rel_10"}
            onClick={() =>
              void runAction("rel_10", () => remoteApi.seekRelative(10))
            }
            title="快进 10 秒"
          >
            +10s
          </Button>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            className="h-8 min-w-10 rounded-lg px-2 text-[11px] font-semibold tabular-nums"
            disabled={controlsDisabled || busyAction === "rel_30"}
            onClick={() =>
              void runAction("rel_30", () => remoteApi.seekRelative(30))
            }
            title="快进 30 秒"
          >
            +30s
          </Button>
          <Button
            type="button"
            variant="destructive"
            size="icon"
            className="size-8 rounded-lg"
            disabled={controlsDisabled || busyAction === "stop"}
            onClick={() => void runAction("stop", () => remoteApi.stop())}
            title="停止投屏"
            aria-label="停止投屏"
          >
            <Square className="size-3 fill-current" />
          </Button>
        </div>

        <div className="flex items-center gap-2 border-t border-border pt-2.5 select-none">
          <Button
            type="button"
            variant={muted ? "destructive" : "ghost"}
            size="icon-sm"
            className={cn(
              "size-7 rounded-lg",
              !muted && "text-muted-foreground hover:text-foreground"
            )}
            disabled={controlsDisabled || busyAction === "mute"}
            onClick={() =>
              void runAction("mute", () => remoteApi.setMute(!muted))
            }
            title={muted ? "取消静音" : "静音"}
            aria-label={muted ? "取消静音" : "静音"}
          >
            {muted || displayVol === 0 ? (
              <VolumeX className="size-3.5" />
            ) : displayVol < 50 ? (
              <Volume1 className="size-3.5" />
            ) : (
              <Volume2 className="size-3.5" />
            )}
          </Button>
          <div className="min-w-0 flex-1">
            <Slider
              aria-label="投屏设备音量"
              min={0}
              max={100}
              step={1}
              value={[muted ? 0 : displayVol]}
              disabled={controlsDisabled}
              onValueChange={(vals) => setVolDraft(vals[0] ?? 0)}
              onValueCommit={(vals) => {
                const target = vals[0] ?? 0;
                setVolDraft(null);
                void runAction("volume", () => remoteApi.setVolume(target));
              }}
              className="h-5 data-[disabled]:cursor-not-allowed data-[disabled]:opacity-45"
            />
          </div>
          <span className="w-9 shrink-0 text-right text-[11px] font-semibold text-muted-foreground tabular-nums">
            {displayVol}%
          </span>
        </div>
      </CardContent>
    </Card>
  );
}
