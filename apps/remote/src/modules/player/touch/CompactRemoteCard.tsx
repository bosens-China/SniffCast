import {
  formatBytes,
  formatDuration,
  type DlnaDevice,
  type PlaybackStatus,
} from "@sniffcast/shared";
import {
  Activity,
  AlertTriangle,
  ListVideo,
  Maximize2,
  Minus,
  Pause,
  Play,
  Plus,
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
import { triggerHaptic } from "@/modules/pwa/helpers";
import type { ScreenWakeLockState } from "@/modules/pwa/useScreenWakeLock";
import { WakeLockToggleButton } from "../PwaStatusBar";
import { RemoteYouTubeStreamStatus } from "../RemoteYouTubeStreamStatus";
import { usePlaybackControls } from "../usePlaybackControls";

interface CompactRemoteCardProps {
  status: PlaybackStatus | null;
  selectedDevice: DlnaDevice | null;
  wsConnected: boolean;
  wakeLock?: ScreenWakeLockState;
  onStatusUpdated: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
  onEnterFocusMode?: () => void;
  onOpenActiveDetail?: () => void;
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
  onOpenActiveDetail,
  onCollapse,
  className,
}: CompactRemoteCardProps) {
  const ctrl = usePlaybackControls({
    status,
    selectedDevice,
    wsConnected,
    onStatusUpdated,
    onToast,
  });

  const streamHealth = status?.stream_health ?? null;
  const magnetStats = status?.magnet_stats ?? null;
  const VolumeIcon =
    ctrl.muted || ctrl.displayVol === 0
      ? VolumeX
      : ctrl.displayVol < 50
        ? Volume1
        : Volume2;

  return (
    <Card
      className={cn(
        "flex flex-col overflow-hidden rounded-2xl border-border bg-card text-card-foreground shadow-sm",
        className
      )}
    >
      <CardHeader className="border-b border-border/70 px-1 py-2 pr-8">
        <div className="flex min-w-0 flex-1 items-center gap-1.5">
          <Badge
            variant="secondary"
            className="max-w-[165px] gap-1 px-2 py-0.5 text-[11px] font-semibold"
            title={ctrl.tvName}
          >
            <Tv className="size-3 shrink-0" />
            <span className="truncate">{ctrl.tvName}</span>
          </Badge>
          <Badge
            variant={ctrl.badge.badgeVariant}
            className="shrink-0 gap-1.5 px-2 py-0.5 text-[10px] font-semibold"
          >
            <span className={cn("size-1.5 shrink-0 rounded-full", ctrl.badge.dotClass)} />
            <span>{ctrl.badge.label}</span>
          </Badge>
        </div>

        <div className="flex shrink-0 items-center gap-1 select-none">
          <WakeLockToggleButton wakeLock={wakeLock} onToast={onToast} variant="compact-icon" />
          {onOpenActiveDetail ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-9 gap-1 rounded-lg px-2 text-xs text-muted-foreground hover:text-foreground"
              onClick={() => {
                triggerHaptic(8);
                onCollapse?.();
                onOpenActiveDetail();
              }}
              title="回到影片详情与选集"
            >
              <ListVideo className="size-4" />
              <span>{(status?.catalog_context?.total_episodes ?? 0) > 1 ? "选集" : "详情"}</span>
            </Button>
          ) : null}
          {onEnterFocusMode ? (
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="size-9 shrink-0 rounded-lg text-muted-foreground hover:text-foreground"
              onClick={() => {
                triggerHaptic(8);
                onEnterFocusMode();
              }}
              title="进入专注遥控模式"
              aria-label="进入专注遥控模式"
            >
              <Maximize2 className="size-4" />
            </Button>
          ) : null}
        </div>
      </CardHeader>

      <CardContent className="flex flex-col gap-4 px-1 pt-3 pb-1">
        <div className="flex min-w-0 flex-col gap-1.5">
          <div className="line-clamp-2 text-sm leading-snug font-semibold text-foreground" title={ctrl.mediaTitle}>
            {ctrl.mediaTitle}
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
              <span>{formatBytes(magnetStats.downloadSpeedBytes) || "0 B"}/s</span>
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
              transitioning={ctrl.transportState === "TRANSITIONING"}
              onStatusUpdated={onStatusUpdated}
              onToast={onToast}
            />
          ) : null}
        </div>

        <div className="flex flex-col gap-1.5 select-none">
          <Slider
            size="touch"
            aria-label="播放进度"
            min={0}
            max={ctrl.sliderMax}
            step={1}
            value={[ctrl.duration > 0 ? ctrl.displayPos : 0]}
            disabled={ctrl.controlsDisabled || ctrl.duration <= 0}
            onValueChange={(vals) => ctrl.setSeekDraft(vals[0] ?? 0)}
            onValueCommit={(vals) => void ctrl.seekTo(vals[0] ?? 0)}
            className="data-[disabled]:cursor-not-allowed data-[disabled]:opacity-45"
          />
          <div className="flex items-center justify-between text-xs font-medium text-muted-foreground tabular-nums">
            <span className={cn(ctrl.seekDraft !== null && "font-semibold text-foreground")}>
              {formatDuration(ctrl.displayPos)}
            </span>
            <span>{ctrl.duration > 0 ? formatDuration(ctrl.duration) : "--:--"}</span>
          </div>
        </div>

        <div className="flex items-center justify-between gap-1.5 select-none">
          {([-30, -10] as const).map((delta) => (
            <Button
              key={delta}
              type="button"
              variant="secondary"
              className="h-11 flex-1 rounded-xl px-2 text-xs font-semibold tabular-nums active:scale-95"
              disabled={ctrl.controlsDisabled || ctrl.busyAction === `rel_${delta}`}
              onClick={() => void ctrl.seekRelative(delta)}
              title={`后退 ${Math.abs(delta)} 秒`}
            >
              {delta}s
            </Button>
          ))}
          <Button
            type="button"
            variant="default"
            size="icon"
            className="size-13 shrink-0 rounded-full shadow-sm active:scale-95"
            disabled={ctrl.controlsDisabled || ctrl.busyAction === "toggle"}
            onClick={() => void ctrl.togglePlay()}
            title={ctrl.isPlaying ? "暂停" : "播放"}
            aria-label={ctrl.isPlaying ? "暂停" : "播放"}
          >
            {ctrl.isPlaying ? (
              <Pause className="size-5 fill-current" />
            ) : (
              <Play className="ml-0.5 size-5 fill-current" />
            )}
          </Button>
          {([10, 30] as const).map((delta) => (
            <Button
              key={delta}
              type="button"
              variant="secondary"
              className="h-11 flex-1 rounded-xl px-2 text-xs font-semibold tabular-nums active:scale-95"
              disabled={ctrl.controlsDisabled || ctrl.busyAction === `rel_${delta}`}
              onClick={() => void ctrl.seekRelative(delta)}
              title={`快进 ${delta} 秒`}
            >
              +{delta}s
            </Button>
          ))}
        </div>

        <div className="flex items-center gap-2 border-t border-border/70 pt-3 select-none">
          <Button
            type="button"
            variant={ctrl.muted ? "destructive" : "secondary"}
            size="icon"
            className="size-10 shrink-0 rounded-xl"
            disabled={ctrl.controlsDisabled || ctrl.busyAction === "mute"}
            onClick={() => void ctrl.toggleMute()}
            title={ctrl.muted ? "取消静音" : "静音"}
            aria-label={ctrl.muted ? "取消静音" : "静音"}
          >
            <VolumeIcon className="size-4" />
          </Button>
          <Button
            type="button"
            variant="outline"
            size="icon"
            className="size-10 shrink-0 rounded-xl active:scale-95"
            disabled={ctrl.controlsDisabled || ctrl.busyAction === "volume"}
            onClick={() => void ctrl.stepVolume(-5)}
            aria-label="音量减 5%"
            title="音量 -5%"
          >
            <Minus className="size-4" />
          </Button>
          <div className="min-w-0 flex-1">
            <Slider
              size="touch"
              aria-label="投屏设备音量"
              min={0}
              max={100}
              step={1}
              value={[ctrl.muted ? 0 : ctrl.displayVol]}
              disabled={ctrl.controlsDisabled}
              onValueChange={(vals) => ctrl.setVolDraft(vals[0] ?? 0)}
              onValueCommit={(vals) => void ctrl.commitVolume(vals[0] ?? 0)}
              className="data-[disabled]:cursor-not-allowed data-[disabled]:opacity-45"
            />
          </div>
          <Button
            type="button"
            variant="outline"
            size="icon"
            className="size-10 shrink-0 rounded-xl active:scale-95"
            disabled={ctrl.controlsDisabled || ctrl.busyAction === "volume"}
            onClick={() => void ctrl.stepVolume(5)}
            aria-label="音量加 5%"
            title="音量 +5%"
          >
            <Plus className="size-4" />
          </Button>
          <span className="w-9 shrink-0 text-right text-xs font-semibold text-muted-foreground tabular-nums">
            {ctrl.displayVol}%
          </span>
        </div>

        <Button
          type="button"
          variant="destructive"
          className="h-10 w-full gap-1.5 rounded-xl text-xs font-semibold active:scale-95"
          disabled={ctrl.controlsDisabled || ctrl.busyAction === "stop"}
          onClick={() => void ctrl.stop()}
        >
          <Square className="size-3.5 fill-current" />
          停止投屏
        </Button>
      </CardContent>
    </Card>
  );
}
