import type { PointerEvent as ReactPointerEvent } from "react";
import {
  Activity,
  ChevronDown,
  GripVertical,
  Pause,
  Play,
  Square,
  Tv,
  Volume1,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import {
  formatBytes,
  formatDuration,
  type PlaybackStatus,
  type RemoteCommandType,
} from "@sniffcast/shared";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent, CardHeader } from "@sniffcast/ui/card";
import { Slider } from "@sniffcast/ui/slider";
import { cn } from "@sniffcast/ui/utils";
import { YouTubeStreamStatus } from "./YouTubeStreamStatus";
import type { PlaybackBadgeInfo } from "./floatingStore";

export interface FloatingRemoteCardProps {
  status: PlaybackStatus;
  gatewayOnline: boolean;
  tvName: string;
  badge: PlaybackBadgeInfo;
  isPlaying: boolean;
  isDragging: boolean;
  controlsDisabled: boolean;
  duration: number;
  displayPos: number;
  dragSeek: number | null;
  displayVol: number;
  sliderVol: number;
  muted: boolean;
  onCommand: (command: RemoteCommandType, value?: number | boolean) => void;
  onSetUi: (ui: { visible?: boolean; expanded?: boolean }) => void;
  onDragPointerDown: (e: ReactPointerEvent<HTMLElement>) => void;
  onDragPointerMove: (e: ReactPointerEvent<HTMLElement>) => void;
  onDragPointerEnd: (e: ReactPointerEvent<HTMLElement>) => void;
  onSeekPointerDown: () => void;
  onSeekValueChange: (values: number[]) => void;
  onVolumePointerDown: () => void;
  onVolumeValueChange: (values: number[]) => void;
}

export function FloatingRemoteCard({
  status,
  gatewayOnline,
  tvName,
  badge,
  isPlaying,
  isDragging,
  controlsDisabled,
  duration,
  displayPos,
  dragSeek,
  displayVol,
  sliderVol,
  muted,
  onCommand,
  onSetUi,
  onDragPointerDown,
  onDragPointerMove,
  onDragPointerEnd,
  onSeekPointerDown,
  onSeekValueChange,
  onVolumePointerDown,
  onVolumeValueChange,
}: FloatingRemoteCardProps) {
  const media = status.media;
  const magnetStats = status.magnet_stats;
  const streamHealth = status.stream_health ?? null;

  return (
    <Card className="flex w-[316px] flex-col overflow-hidden rounded-2xl border-border bg-card/95 text-card-foreground shadow-2xl backdrop-blur-xl">
      <CardHeader
        className={cn(
          "touch-none border-b border-border px-2.5 py-2 pl-3",
          isDragging ? "cursor-grabbing" : "cursor-grab"
        )}
        onPointerDown={onDragPointerDown}
        onPointerMove={onDragPointerMove}
        onPointerUp={onDragPointerEnd}
        onPointerCancel={onDragPointerEnd}
        title="按住拖动悬浮遥控器"
      >
        <div className="flex min-w-0 flex-1 items-center gap-1.5">
          <span
            className="inline-flex shrink-0 items-center text-muted-foreground/60"
            aria-hidden="true"
          >
            <GripVertical className="size-3.5" />
          </span>
          <Badge
            variant="secondary"
            className="max-w-[122px] gap-1 px-2 py-0.5 text-[11px] font-semibold"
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

        <div className="flex shrink-0 items-center gap-0.5" data-no-drag="true">
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            className="size-6.5 rounded-md text-muted-foreground hover:text-foreground"
            onClick={() => onSetUi({ expanded: false })}
            title="收起为悬浮胶囊"
            aria-label="收起"
          >
            <ChevronDown className="size-3.5" />
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            className="size-6.5 rounded-md text-muted-foreground hover:bg-destructive/15 hover:text-destructive"
            onClick={() => onSetUi({ visible: false })}
            title="隐藏悬浮遥控器（不停止电视播放）"
            aria-label="隐藏"
          >
            <X className="size-3.5" />
          </Button>
        </div>
      </CardHeader>

      <CardContent className="flex flex-col gap-2.5 px-3.5 pt-2.5 pb-3.5">
        <div className="flex min-w-0 flex-col gap-1">
          <div
            className="truncate text-[13px] leading-snug font-semibold text-foreground"
            title={media.title}
          >
            {media.title}
          </div>
          {magnetStats ? (
            <div className="flex items-center gap-1.5 truncate text-[11px] font-medium text-muted-foreground tabular-nums">
              <Activity className="size-3 shrink-0 text-emerald-500" />
              <span>
                {formatBytes(magnetStats.downloadSpeedBytes) || "0 B"}/s
              </span>
              <span>· {magnetStats.peers} peers</span>
              {magnetStats.preloadPercent > 0 &&
              magnetStats.preloadPercent < 100 ? (
                <span>· 缓冲 {magnetStats.preloadPercent}%</span>
              ) : null}
            </div>
          ) : streamHealth ? (
            <YouTubeStreamStatus
              key={streamHealth.session_id}
              health={streamHealth}
              online={gatewayOnline}
              transitioning={status.transport_state === "TRANSITIONING"}
            />
          ) : null}
        </div>

        <div className="flex flex-col gap-1.5">
          <Slider
            min={0}
            max={duration > 0 ? duration : 100}
            step={1}
            value={[duration > 0 ? displayPos : 0]}
            disabled={controlsDisabled || duration <= 0}
            onPointerDownCapture={onSeekPointerDown}
            onValueChange={onSeekValueChange}
            aria-label="播放进度"
            data-no-drag="true"
            className="h-4.5 data-[disabled]:cursor-not-allowed data-[disabled]:opacity-45"
          />
          <div className="flex items-center justify-between gap-2 text-[11px] leading-tight font-medium whitespace-nowrap text-muted-foreground tabular-nums">
            <span className={cn(dragSeek !== null && "font-semibold text-foreground")}>
              {formatDuration(displayPos)}
            </span>
            <span>{duration > 0 ? formatDuration(duration) : "--:--"}</span>
          </div>
        </div>

        <div className="flex items-center justify-between gap-1.5">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            className="h-8 min-w-10 rounded-lg px-2 text-[11px] font-semibold tabular-nums"
            disabled={controlsDisabled}
            onClick={() => onCommand("seek_relative", -30)}
            title="后退 30 秒"
          >
            -30s
          </Button>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            className="h-8 min-w-10 rounded-lg px-2 text-[11px] font-semibold tabular-nums"
            disabled={controlsDisabled}
            onClick={() => onCommand("seek_relative", -10)}
            title="后退 10 秒"
          >
            -10s
          </Button>
          <Button
            type="button"
            variant="default"
            size="icon"
            className="size-10.5 rounded-full bg-primary text-primary-foreground shadow-sm hover:bg-primary/90 active:scale-95"
            disabled={controlsDisabled}
            onClick={() => onCommand(isPlaying ? "pause" : "play")}
            title={isPlaying ? "暂停" : "播放"}
            aria-label={isPlaying ? "暂停" : "播放"}
          >
            {isPlaying ? (
              <Pause className="size-4.5 fill-current" />
            ) : (
              <Play className="ml-0.5 size-4.5 fill-current" />
            )}
          </Button>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            className="h-8 min-w-10 rounded-lg px-2 text-[11px] font-semibold tabular-nums"
            disabled={controlsDisabled}
            onClick={() => onCommand("seek_relative", 10)}
            title="快进 10 秒"
          >
            +10s
          </Button>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            className="h-8 min-w-10 rounded-lg px-2 text-[11px] font-semibold tabular-nums"
            disabled={controlsDisabled}
            onClick={() => onCommand("seek_relative", 30)}
            title="快进 30 秒"
          >
            +30s
          </Button>
          <Button
            type="button"
            variant="destructive"
            size="icon"
            className="size-8 rounded-lg"
            disabled={controlsDisabled}
            onClick={() => onCommand("stop")}
            title="停止投屏"
            aria-label="停止投屏"
          >
            <Square className="size-3 fill-current" />
          </Button>
        </div>

        <div className="flex items-center gap-2 border-t border-border pt-2.5">
          <Button
            type="button"
            variant={muted ? "destructive" : "ghost"}
            size="icon-sm"
            className={cn(
              "size-7 rounded-lg",
              !muted && "text-muted-foreground hover:text-foreground"
            )}
            disabled={controlsDisabled}
            onClick={() => onCommand("mute", !muted)}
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
              min={0}
              max={100}
              step={1}
              value={[sliderVol]}
              disabled={controlsDisabled}
              onPointerDownCapture={onVolumePointerDown}
              onValueChange={onVolumeValueChange}
              aria-label="电视音量"
              data-no-drag="true"
              className="h-4.5 data-[disabled]:cursor-not-allowed data-[disabled]:opacity-45"
            />
          </div>
          <span className="w-8.5 shrink-0 text-right text-[11px] font-semibold text-muted-foreground tabular-nums">
            {displayVol}%
          </span>
        </div>
      </CardContent>
    </Card>
  );
}
