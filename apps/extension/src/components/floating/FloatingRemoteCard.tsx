import type {
  CSSProperties,
  ChangeEvent,
  PointerEvent as ReactPointerEvent,
} from "react";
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
import { YouTubeStreamStatus } from "./YouTubeStreamStatus";
import type { BadgeKind } from "./floatingStore";

export interface FloatingRemoteCardProps {
  status: PlaybackStatus;
  gatewayOnline: boolean;
  tvName: string;
  badge: { label: string; kind: BadgeKind };
  isPlaying: boolean;
  controlsDisabled: boolean;
  duration: number;
  displayPos: number;
  dragSeek: number | null;
  seekPercent: number;
  displayVol: number;
  muted: boolean;
  volumeFillPercent: number;
  onCommand: (command: RemoteCommandType, value?: number | boolean) => void;
  onSetUi: (ui: { visible?: boolean; expanded?: boolean }) => void;
  onDragPointerDown: (e: ReactPointerEvent<HTMLElement>) => void;
  onDragPointerMove: (e: ReactPointerEvent<HTMLElement>) => void;
  onDragPointerEnd: (e: ReactPointerEvent<HTMLElement>) => void;
  onSeekPointerDown: () => void;
  onSeekChange: (e: ChangeEvent<HTMLInputElement>) => void;
  onVolumePointerDown: () => void;
  onVolumeChange: (e: ChangeEvent<HTMLInputElement>) => void;
}

export function FloatingRemoteCard({
  status,
  gatewayOnline,
  tvName,
  badge,
  isPlaying,
  controlsDisabled,
  duration,
  displayPos,
  dragSeek,
  seekPercent,
  displayVol,
  muted,
  volumeFillPercent,
  onCommand,
  onSetUi,
  onDragPointerDown,
  onDragPointerMove,
  onDragPointerEnd,
  onSeekPointerDown,
  onSeekChange,
  onVolumePointerDown,
  onVolumeChange,
}: FloatingRemoteCardProps) {
  const media = status.media;
  const magnetStats = status.magnet_stats;
  const streamHealth = status.stream_health ?? null;

  const seekSliderStyle = {
    "--sc-fill": `${seekPercent.toFixed(2)}%`,
  } as CSSProperties;

  const volumeSliderStyle = {
    "--sc-fill": `${volumeFillPercent}%`,
  } as CSSProperties;

  return (
    <div className="sc-card">
      <div
        className="sc-header"
        onPointerDown={onDragPointerDown}
        onPointerMove={onDragPointerMove}
        onPointerUp={onDragPointerEnd}
        onPointerCancel={onDragPointerEnd}
        title="按住拖动悬浮遥控器"
      >
        <div className="sc-header-left">
          <span className="sc-grip" aria-hidden="true">
            <GripVertical size={13} strokeWidth={2} />
          </span>
          <span className="sc-tv-pill" title={tvName}>
            <Tv size={11} strokeWidth={2.2} />
            <span className="sc-tv-pill-text">{tvName}</span>
          </span>
          <span className={`sc-status-badge ${badge.kind}`}>
            <span className={`sc-dot ${badge.kind}`} />
            <span>{badge.label}</span>
          </span>
        </div>

        <div className="sc-header-actions" data-no-drag="true">
          <button
            type="button"
            className="sc-btn sc-icon-btn"
            onClick={() => onSetUi({ expanded: false })}
            title="收起为悬浮胶囊"
            aria-label="收起"
          >
            <ChevronDown size={15} strokeWidth={2.2} />
          </button>
          <button
            type="button"
            className="sc-btn sc-icon-btn sc-close-btn"
            onClick={() => onSetUi({ visible: false })}
            title="隐藏悬浮遥控器（不停止电视播放）"
            aria-label="隐藏"
          >
            <X size={14} strokeWidth={2.2} />
          </button>
        </div>
      </div>

      <div className="sc-body">
        <div className="sc-media-info">
          <div className="sc-media-title" title={media.title}>
            {media.title}
          </div>
          {magnetStats ? (
            <div className="sc-magnet-stats">
              <Activity size={11} strokeWidth={2.2} />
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

        <div className="sc-progress-section">
          <div className="sc-slider-wrap">
            <input
              type="range"
              className="sc-slider"
              min={0}
              max={duration > 0 ? duration : 100}
              step={1}
              value={duration > 0 ? displayPos : 0}
              disabled={controlsDisabled || duration <= 0}
              style={seekSliderStyle}
              onPointerDown={onSeekPointerDown}
              onChange={onSeekChange}
              aria-label="播放进度"
            />
          </div>
          <div className="sc-time-row">
            <span className={dragSeek !== null ? "sc-time-preview" : undefined}>
              {formatDuration(displayPos)}
            </span>
            <span>{duration > 0 ? formatDuration(duration) : "--:--"}</span>
          </div>
        </div>

        <div className="sc-transport">
          <button
            type="button"
            className="sc-btn sc-seek-btn"
            disabled={controlsDisabled}
            onClick={() => onCommand("seek_relative", -30)}
            title="后退 30 秒"
          >
            -30s
          </button>
          <button
            type="button"
            className="sc-btn sc-seek-btn"
            disabled={controlsDisabled}
            onClick={() => onCommand("seek_relative", -10)}
            title="后退 10 秒"
          >
            -10s
          </button>
          <button
            type="button"
            className="sc-btn sc-play-btn"
            disabled={controlsDisabled}
            onClick={() => onCommand(isPlaying ? "pause" : "play")}
            title={isPlaying ? "暂停" : "播放"}
            aria-label={isPlaying ? "暂停" : "播放"}
          >
            {isPlaying ? (
              <Pause size={18} strokeWidth={2.4} fill="currentColor" />
            ) : (
              <Play
                size={18}
                strokeWidth={2.4}
                fill="currentColor"
                style={{ marginLeft: "2px" }}
              />
            )}
          </button>
          <button
            type="button"
            className="sc-btn sc-seek-btn"
            disabled={controlsDisabled}
            onClick={() => onCommand("seek_relative", 10)}
            title="快进 10 秒"
          >
            +10s
          </button>
          <button
            type="button"
            className="sc-btn sc-seek-btn"
            disabled={controlsDisabled}
            onClick={() => onCommand("seek_relative", 30)}
            title="快进 30 秒"
          >
            +30s
          </button>
          <button
            type="button"
            className="sc-btn sc-stop-btn"
            disabled={controlsDisabled}
            onClick={() => onCommand("stop")}
            title="停止投屏"
            aria-label="停止投屏"
          >
            <Square size={12} strokeWidth={2.4} fill="currentColor" />
          </button>
        </div>

        <div className="sc-volume-row">
          <button
            type="button"
            className={
              muted ? "sc-btn sc-mute-btn muted" : "sc-btn sc-mute-btn"
            }
            disabled={controlsDisabled}
            onClick={() => onCommand("mute", !muted)}
            title={muted ? "取消静音" : "静音"}
            aria-label={muted ? "取消静音" : "静音"}
          >
            {muted || displayVol === 0 ? (
              <VolumeX size={15} strokeWidth={2.2} />
            ) : displayVol < 50 ? (
              <Volume1 size={15} strokeWidth={2.2} />
            ) : (
              <Volume2 size={15} strokeWidth={2.2} />
            )}
          </button>
          <div className="sc-volume-slider-wrap">
            <div className="sc-slider-wrap">
              <input
                type="range"
                className="sc-slider"
                min={0}
                max={100}
                step={1}
                value={displayVol}
                disabled={controlsDisabled}
                style={volumeSliderStyle}
                onPointerDown={onVolumePointerDown}
                onChange={onVolumeChange}
                aria-label="电视音量"
              />
            </div>
          </div>
          <span className="sc-volume-value">{displayVol}%</span>
        </div>
      </div>
    </div>
  );
}
