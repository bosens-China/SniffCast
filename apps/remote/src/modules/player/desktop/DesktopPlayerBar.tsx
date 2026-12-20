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
  ListVideo,
  Maximize2,
  Pause,
  Play,
  Square,
  Volume1,
  Volume2,
  VolumeX,
} from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { Slider } from "@sniffcast/ui/slider";
import { cn } from "@sniffcast/ui/utils";
import { RemoteYouTubeStreamStatus } from "../RemoteYouTubeStreamStatus";
import { usePlaybackControls } from "../usePlaybackControls";

interface DesktopPlayerBarProps {
  visible: boolean;
  status: PlaybackStatus | null;
  selectedDevice: DlnaDevice | null;
  wsConnected: boolean;
  onEnterFocusMode?: () => void;
  onOpenActiveDetail?: () => void;
  onStatusUpdated: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

/** Persistent PC desktop bottom playback console (Spotify/Plex style, >= 1024px). */
export function DesktopPlayerBar({
  visible,
  status,
  selectedDevice,
  wsConnected,
  onEnterFocusMode,
  onOpenActiveDetail,
  onStatusUpdated,
  onToast,
}: DesktopPlayerBarProps) {
  const [telemetryOpen, setTelemetryOpen] = useState(false);
  const ctrl = usePlaybackControls({
    status,
    selectedDevice,
    wsConnected,
    onStatusUpdated,
    onToast,
  });

  if (!visible) return null;

  const streamHealth = status?.stream_health ?? null;
  const magnetStats = status?.magnet_stats ?? null;
  const hasTelemetry = Boolean(streamHealth || magnetStats || status?.error);
  const VolumeIcon =
    ctrl.muted || ctrl.displayVol === 0
      ? VolumeX
      : ctrl.displayVol < 50
        ? Volume1
        : Volume2;

  return (
    <aside
      aria-label="桌面投屏播控条"
      className="fixed right-0 bottom-0 left-60 z-40 flex h-20 items-center justify-between gap-5 border-t border-border bg-card/95 px-5 shadow-lg backdrop-blur-md select-none"
    >
      <div className="flex w-[270px] shrink-0 items-center gap-2.5 xl:w-[320px]">
        <span className={cn("size-2.5 shrink-0 rounded-full", ctrl.badge.dotClass)} />
        <div className="min-w-0 flex-1">
          <p className="truncate text-xs font-semibold text-foreground" title={ctrl.mediaTitle}>
            {ctrl.mediaTitle}
          </p>
          <p className="truncate text-[11px] text-muted-foreground">
            {ctrl.tvName} · {ctrl.badge.label}
          </p>
        </div>
        {onOpenActiveDetail ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-7 shrink-0 gap-1 px-2 text-[11px]"
            onClick={onOpenActiveDetail}
            title="回到影片详情与选集"
          >
            <ListVideo className="size-3.5" />
            {(status?.catalog_context?.total_episodes ?? 0) > 1 ? "选集" : "详情"}
          </Button>
        ) : null}
      </div>

      <div className="flex max-w-xl min-w-0 flex-1 flex-col items-center gap-1.5">
        <div className="flex items-center gap-1.5">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 px-2 text-[11px] font-medium text-muted-foreground tabular-nums hover:text-foreground"
            disabled={ctrl.controlsDisabled || ctrl.busyAction === "rel_-30"}
            onClick={() => void ctrl.seekRelative(-30)}
            title="后退 30 秒 (Shift+←)"
          >
            -30s
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 px-2 text-[11px] font-medium text-muted-foreground tabular-nums hover:text-foreground"
            disabled={ctrl.controlsDisabled || ctrl.busyAction === "rel_-10"}
            onClick={() => void ctrl.seekRelative(-10)}
            title="后退 10 秒 (←)"
          >
            -10s
          </Button>
          <Button
            type="button"
            variant="default"
            size="icon"
            className="size-9 rounded-full shadow-xs active:scale-95"
            disabled={ctrl.controlsDisabled || ctrl.busyAction === "toggle"}
            onClick={() => void ctrl.togglePlay()}
            aria-label={ctrl.isPlaying ? "暂停" : "播放"}
            title={ctrl.isPlaying ? "暂停 (Space)" : "播放 (Space)"}
          >
            {ctrl.isPlaying ? (
              <Pause className="size-4 fill-current" />
            ) : (
              <Play className="ml-0.5 size-4 fill-current" />
            )}
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 px-2 text-[11px] font-medium text-muted-foreground tabular-nums hover:text-foreground"
            disabled={ctrl.controlsDisabled || ctrl.busyAction === "rel_10"}
            onClick={() => void ctrl.seekRelative(10)}
            title="快进 10 秒 (→)"
          >
            +10s
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 px-2 text-[11px] font-medium text-muted-foreground tabular-nums hover:text-foreground"
            disabled={ctrl.controlsDisabled || ctrl.busyAction === "rel_30"}
            onClick={() => void ctrl.seekRelative(30)}
            title="快进 30 秒 (Shift+→)"
          >
            +30s
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            className="size-7 text-muted-foreground hover:bg-destructive/15 hover:text-destructive"
            disabled={ctrl.controlsDisabled || ctrl.busyAction === "stop"}
            onClick={() => void ctrl.stop()}
            aria-label="停止投屏"
            title="停止投屏"
          >
            <Square className="size-3.5 fill-current" />
          </Button>
        </div>

        <div className="flex w-full items-center gap-2.5">
          <span
            className={cn(
              "w-12 shrink-0 text-right font-mono text-[11px] text-muted-foreground tabular-nums",
              ctrl.seekDraft !== null && "font-semibold text-foreground"
            )}
          >
            {formatDuration(ctrl.displayPos)}
          </span>
          <Slider
            aria-label="播放进度"
            min={0}
            max={ctrl.sliderMax}
            step={1}
            value={[ctrl.duration > 0 ? ctrl.displayPos : 0]}
            disabled={ctrl.controlsDisabled || ctrl.duration <= 0}
            onValueChange={(vals) => ctrl.setSeekDraft(vals[0] ?? 0)}
            onValueCommit={(vals) => void ctrl.seekTo(vals[0] ?? 0)}
            className="h-4 flex-1 data-[disabled]:cursor-not-allowed data-[disabled]:opacity-45"
          />
          <span className="w-12 shrink-0 font-mono text-[11px] text-muted-foreground tabular-nums">
            {ctrl.duration > 0 ? formatDuration(ctrl.duration) : "--:--"}
          </span>
        </div>
      </div>

      <div className="relative flex w-[250px] shrink-0 items-center justify-end gap-2 xl:w-[290px]">
        {hasTelemetry ? (
          <Button
            type="button"
            variant={telemetryOpen ? "secondary" : "ghost"}
            size="sm"
            className={cn(
              "h-7 gap-1 px-2 text-[11px] tabular-nums",
              status?.error ? "text-destructive" : "text-muted-foreground"
            )}
            onClick={() => setTelemetryOpen((v) => !v)}
            title="流媒体状态与画质切换"
          >
            {status?.error ? (
              <AlertTriangle className="size-3.5" />
            ) : (
              <Activity className="size-3.5 text-emerald-500" />
            )}
            <span className="hidden xl:inline">
              {status?.error
                ? "异常"
                : magnetStats
                  ? `${formatBytes(magnetStats.downloadSpeedBytes) || "0 B"}/s`
                  : streamHealth?.height
                    ? `${streamHealth.height}p`
                    : "流状态"}
            </span>
          </Button>
        ) : null}

        {telemetryOpen && hasTelemetry ? (
          <div className="absolute right-0 bottom-14 z-50 w-80 rounded-2xl border border-border bg-card p-3 shadow-2xl">
            {status?.error ? (
              <div className="mb-2 flex items-start gap-1.5 rounded-lg border border-destructive/30 bg-destructive/10 px-2.5 py-1.5 text-xs text-destructive">
                <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
                <span className="break-words">{status.error}</span>
              </div>
            ) : null}
            {magnetStats ? (
              <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground tabular-nums">
                <Activity className="size-3.5 text-emerald-500" />
                <span>{formatBytes(magnetStats.downloadSpeedBytes) || "0 B"}/s</span>
                <span>· {magnetStats.peers} peers</span>
                <span>· 预加载 {magnetStats.preloadPercent}%</span>
              </div>
            ) : streamHealth ? (
              <RemoteYouTubeStreamStatus
                key={streamHealth.session_id || "desk-yt-health"}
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
        ) : null}

        <Button
          type="button"
          variant={ctrl.muted ? "destructive" : "ghost"}
          size="icon-sm"
          className="size-7 text-muted-foreground hover:text-foreground"
          disabled={ctrl.controlsDisabled || ctrl.busyAction === "mute"}
          onClick={() => void ctrl.toggleMute()}
          aria-label={ctrl.muted ? "取消静音" : "静音"}
          title={ctrl.muted ? "取消静音 (M)" : "静音 (M)"}
        >
          <VolumeIcon className="size-3.5" />
        </Button>

        <div className="w-22 shrink-0">
          <Slider
            aria-label="投屏设备音量"
            min={0}
            max={100}
            step={1}
            value={[ctrl.muted ? 0 : ctrl.displayVol]}
            disabled={ctrl.controlsDisabled}
            onValueChange={(vals) => ctrl.setVolDraft(vals[0] ?? 0)}
            onValueCommit={(vals) => void ctrl.commitVolume(vals[0] ?? 0)}
            className="h-4 data-[disabled]:cursor-not-allowed data-[disabled]:opacity-45"
          />
        </div>
        <span className="w-8 shrink-0 text-right font-mono text-[11px] text-muted-foreground tabular-nums">
          {ctrl.displayVol}%
        </span>

        {onEnterFocusMode ? (
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            className="size-7 text-muted-foreground hover:text-foreground"
            onClick={onEnterFocusMode}
            aria-label="专注遥控视图"
            title="大屏专注遥控"
          >
            <Maximize2 className="size-3.5" />
          </Button>
        ) : null}
      </div>
    </aside>
  );
}
