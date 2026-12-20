import { useEffect } from "react";
import {
  formatBytes,
  formatDuration,
  type DlnaDevice,
  type PlaybackStatus,
  type ScheduledPowerTask,
} from "@sniffcast/shared";
import {
  Activity, AlertTriangle, ListVideo, Minimize2, Minus, MoonStar,
  Pause, Play, Plus, Power, RefreshCw, Square, Tv, Volume1, Volume2, VolumeX,
} from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { Slider } from "@sniffcast/ui/slider";
import { cn } from "@sniffcast/ui/utils";
import { formatCountdown } from "@/modules/power/helpers";
import { triggerHaptic } from "@/modules/pwa/helpers";
import type { ScreenWakeLockState } from "@/modules/pwa/useScreenWakeLock";
import { WakeLockToggleButton } from "./PwaStatusBar";
import { RemoteYouTubeStreamStatus } from "./RemoteYouTubeStreamStatus";
import { usePlaybackControls } from "./usePlaybackControls";

interface FocusRemoteOverlayProps {
  open: boolean;
  status: PlaybackStatus | null;
  selectedDevice: DlnaDevice | null;
  wsConnected: boolean;
  wakeLock: ScreenWakeLockState;
  powerPending: ScheduledPowerTask | null;
  powerRemainingSeconds: number;
  onOpenPower: () => void;
  onOpenDevices?: () => void;
  onOpenActiveDetail?: () => void;
  onRetryConnection?: () => void;
  onExit: () => void;
  onStatusUpdated: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

const SEEK_LEFT = [{ delta: -30, label: "-30s", title: "后退 30 秒" }, { delta: -10, label: "-10s", title: "后退 10 秒" }] as const;
const SEEK_RIGHT = [{ delta: 10, label: "+10s", title: "快进 10 秒" }, { delta: 30, label: "+30s", title: "快进 30 秒" }] as const;

export function FocusRemoteOverlay(props: FocusRemoteOverlayProps) {
  const {
    open, status, selectedDevice, wsConnected, wakeLock,
    powerPending, powerRemainingSeconds, onOpenPower, onOpenDevices, onOpenActiveDetail,
    onRetryConnection, onExit, onStatusUpdated, onToast,
  } = props;
  const ctrl = usePlaybackControls({
    status,
    selectedDevice,
    wsConnected,
    onStatusUpdated,
    onToast,
  });

  useEffect(() => {
    if (!open) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return;
      if (event.key === "Escape") onExit();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [open, onExit]);

  if (!open) return null;

  const streamHealth = status?.stream_health ?? null;
  const magnetStats = status?.magnet_stats ?? null;
  const PowerIcon = powerPending?.action === "shutdown" ? Power : MoonStar;

  const renderSeekButton = (item: { delta: number; label: string; title: string }) => {
    const key = `rel_${item.delta}`;
    return (
      <Button
        key={key}
        type="button"
        variant="secondary"
        className="h-12 flex-1 rounded-xl text-xs font-semibold tabular-nums active:scale-95 sm:h-14 sm:max-w-24 sm:text-sm"
        disabled={ctrl.controlsDisabled || ctrl.busyAction === key}
        onClick={() => void ctrl.seekRelative(item.delta)}
        title={item.title}
      >
        {item.label}
      </Button>
    );
  };

  const VolumeIcon =
    ctrl.muted || ctrl.displayVol === 0 ? VolumeX : ctrl.displayVol < 50 ? Volume1 : Volume2;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="专注遥控模式"
      className="fixed inset-0 z-50 flex flex-col bg-background text-foreground pt-[env(safe-area-inset-top)] pr-[env(safe-area-inset-right)] pb-[env(safe-area-inset-bottom)] pl-[env(safe-area-inset-left)]"
    >
      <header className="flex shrink-0 items-center justify-between gap-2 border-b border-border px-4 py-3 sm:px-6">
        <div className="flex min-w-0 items-center gap-2">
          {onOpenDevices ? (
            <button
              type="button"
              onClick={() => { triggerHaptic(8); onOpenDevices(); }}
              className="inline-flex max-w-[180px] cursor-pointer items-center gap-1.5 rounded-lg border border-border bg-secondary px-2.5 py-1 text-xs font-semibold text-secondary-foreground transition-colors hover:bg-secondary/80 sm:max-w-[260px]"
              title={`切换投屏设备：${ctrl.tvName}`}
            >
              <Tv className="size-3.5 shrink-0" />
              <span className="truncate">{ctrl.tvName}</span>
            </button>
          ) : (
            <Badge
              variant="secondary"
              className="max-w-[180px] gap-1.5 px-2.5 py-1 text-xs font-semibold sm:max-w-[260px]"
              title={ctrl.tvName}
            >
              <Tv className="size-3.5 shrink-0" />
              <span className="truncate">{ctrl.tvName}</span>
            </Badge>
          )}
          <Badge
            variant={ctrl.badge.badgeVariant}
            className="shrink-0 gap-1.5 px-2.5 py-1 text-[11px] font-semibold"
          >
            <span className={cn("size-2 shrink-0 rounded-full", ctrl.badge.dotClass)} />
            <span>{ctrl.badge.label}</span>
          </Badge>
        </div>

        <div className="flex shrink-0 items-center gap-1.5 select-none">
          <WakeLockToggleButton wakeLock={wakeLock} onToast={onToast} variant="pill" />
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-9 gap-1.5 rounded-xl px-3 text-xs font-medium"
            onClick={() => { triggerHaptic(8); onExit(); }}
          >
            <Minimize2 className="size-3.5" />
            <span>退出专注</span>
          </Button>
        </div>
      </header>

      <div className="flex flex-1 flex-col overflow-y-auto px-4 py-5 sm:px-8 sm:py-8">
        <div className="mx-auto my-auto flex w-full max-w-2xl flex-col gap-5 sm:gap-6">
          {!wsConnected ? (
            <div
              role="status"
              className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-border bg-card px-3.5 py-2.5 text-xs"
            >
              <div className="flex min-w-0 items-center gap-2">
                <span className="size-2 shrink-0 animate-pulse rounded-full bg-amber-500" />
                <span className="text-muted-foreground">
                  正在重新连接网关… 若网关电脑已休眠，唤醒后将自动恢复
                </span>
              </div>
              {onRetryConnection ? (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="h-7 shrink-0 px-2.5 text-xs"
                  onClick={() => { triggerHaptic(8); onRetryConnection(); }}
                >
                  <RefreshCw className="size-3" />
                  立即重连
                </Button>
              ) : null}
            </div>
          ) : null}

          {powerPending ? (
            <button
              type="button"
              onClick={() => { triggerHaptic(8); onOpenPower(); }}
              className="flex w-full cursor-pointer items-center justify-between gap-3 rounded-xl border border-amber-500/40 bg-card px-4 py-2.5 text-left text-xs transition-colors hover:bg-muted/60"
            >
              <span className="flex min-w-0 items-center gap-2.5">
                <span className="relative flex size-7 shrink-0 items-center justify-center rounded-lg bg-muted text-foreground">
                  <PowerIcon className="size-3.5" />
                  <span className="absolute -top-0.5 -right-0.5 size-2 animate-pulse rounded-full bg-amber-500" />
                </span>
                <span className="truncate font-medium text-foreground">
                  电脑将在{" "}
                  <strong className="font-mono text-sm tabular-nums">
                    {formatCountdown(powerRemainingSeconds)}
                  </strong>{" "}
                  后「{powerPending.label}」
                </span>
              </span>
              <span className="shrink-0 text-[11px] font-medium text-muted-foreground">
                管理计划
              </span>
            </button>
          ) : null}

          <div className="flex flex-col gap-2.5 text-center sm:text-left">
            <h2
              className="line-clamp-2 text-xl leading-snug font-bold tracking-tight text-foreground sm:text-2xl"
              title={ctrl.mediaTitle}
            >
              {ctrl.mediaTitle}
            </h2>

            {status?.error ? (
              <div className="flex items-start gap-2 rounded-xl border border-destructive/30 bg-destructive/10 px-3 py-2 text-left text-xs text-destructive">
                <AlertTriangle className="mt-0.5 size-4 shrink-0" />
                <span className="break-words">{status.error}</span>
              </div>
            ) : null}

            {magnetStats ? (
              <div className="flex flex-wrap items-center justify-center gap-2 rounded-xl border border-border bg-card px-3 py-2 text-xs font-medium text-muted-foreground tabular-nums sm:justify-start">
                <Activity className="size-3.5 shrink-0 text-emerald-500" />
                <span>{formatBytes(magnetStats.downloadSpeedBytes) || "0 B"}/s</span>
                <span>· {magnetStats.peers} peers</span>
                <span>· 预加载 {magnetStats.preloadPercent}%</span>
              </div>
            ) : streamHealth ? (
              <RemoteYouTubeStreamStatus
                key={streamHealth.session_id || "focus-yt-health"}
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

          <section className="flex flex-col gap-6 rounded-2xl border border-border bg-card p-5 shadow-sm select-none sm:p-7">
            <div className="flex flex-col gap-2.5">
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
              <div className="flex items-center justify-between text-sm font-semibold text-muted-foreground tabular-nums">
                <span className={cn(ctrl.seekDraft !== null && "text-foreground")}>
                  {formatDuration(ctrl.displayPos)}
                </span>
                <span>{ctrl.duration > 0 ? formatDuration(ctrl.duration) : "--:--"}</span>
              </div>
            </div>

            <div className="flex items-center justify-between gap-2 sm:justify-center sm:gap-4">
              {SEEK_LEFT.map(renderSeekButton)}
              <Button
                type="button"
                variant="default"
                size="icon"
                className="size-16 shrink-0 rounded-full shadow-md active:scale-95 sm:size-20"
                disabled={ctrl.controlsDisabled || ctrl.busyAction === "toggle"}
                onClick={() => void ctrl.togglePlay()}
                title={ctrl.isPlaying ? "暂停" : "播放"}
                aria-label={ctrl.isPlaying ? "暂停" : "播放"}
              >
                {ctrl.isPlaying ? (
                  <Pause className="size-7 fill-current sm:size-8" />
                ) : (
                  <Play className="ml-1 size-7 fill-current sm:size-8" />
                )}
              </Button>
              {SEEK_RIGHT.map(renderSeekButton)}
            </div>

            <div className="flex flex-col gap-4 border-t border-border pt-5">
              <div className="flex items-center gap-2.5">
                <Button
                  type="button"
                  variant={ctrl.muted ? "destructive" : "secondary"}
                  size="icon"
                  className="size-11 shrink-0 rounded-xl active:scale-95"
                  disabled={ctrl.controlsDisabled || ctrl.busyAction === "mute"}
                  onClick={() => void ctrl.toggleMute()}
                  title={ctrl.muted ? "取消静音" : "静音"}
                  aria-label={ctrl.muted ? "取消静音" : "静音"}
                >
                  <VolumeIcon className="size-5" />
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="icon"
                  className="size-11 shrink-0 rounded-xl active:scale-95"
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
                  className="size-11 shrink-0 rounded-xl active:scale-95"
                  disabled={ctrl.controlsDisabled || ctrl.busyAction === "volume"}
                  onClick={() => void ctrl.stepVolume(5)}
                  aria-label="音量加 5%"
                  title="音量 +5%"
                >
                  <Plus className="size-4" />
                </Button>
                <span className="w-10 shrink-0 text-right text-sm font-semibold text-muted-foreground tabular-nums">
                  {ctrl.displayVol}%
                </span>
              </div>

              <div className="flex items-center gap-2.5">
                {onOpenActiveDetail ? (
                  <Button
                    type="button"
                    variant="secondary"
                    className="h-11 flex-1 gap-2 rounded-xl px-4 text-xs font-semibold active:scale-95 sm:text-sm"
                    onClick={() => {
                      triggerHaptic(8);
                      onExit();
                      onOpenActiveDetail();
                    }}
                  >
                    <ListVideo className="size-4" />
                    <span>
                      {(status?.catalog_context?.total_episodes ?? 0) > 1 ? "切换选集" : "影片详情"}
                    </span>
                  </Button>
                ) : null}
                <Button
                  type="button"
                  variant="destructive"
                  className={cn(
                    "h-11 gap-2 rounded-xl px-4 text-xs font-semibold active:scale-95 sm:text-sm",
                    onOpenActiveDetail ? "flex-1" : "w-full"
                  )}
                  disabled={ctrl.controlsDisabled || ctrl.busyAction === "stop"}
                  onClick={() => void ctrl.stop()}
                  title="停止投屏"
                >
                  <Square className="size-3.5 fill-current" />
                  <span>停止投屏</span>
                </Button>
              </div>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
