import { useState } from "react";
import {
  formatDuration,
  type DlnaDevice,
  type PlaybackStatus,
} from "@sniffcast/shared";
import { ChevronUp, Maximize2, Pause, Play, Square } from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { cn } from "@sniffcast/ui/utils";
import { remoteApi } from "@/modules/hooks/client";
import { triggerHaptic } from "@/modules/pwa/helpers";
import type { ScreenWakeLockState } from "@/modules/pwa/useScreenWakeLock";
import { resolvePlaybackBadgeInfo } from "@/modules/sniff/helpers";
import { CompactRemoteCard } from "./CompactRemoteCard";

interface MobileRemoteDockProps {
  visible: boolean;
  expanded: boolean;
  status: PlaybackStatus | null;
  selectedDevice: DlnaDevice | null;
  wsConnected: boolean;
  wakeLock?: ScreenWakeLockState;
  onExpand: () => void;
  onCollapse: () => void;
  onEnterFocusMode?: () => void;
  onStatusUpdated: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function MobileRemoteDock({
  visible,
  expanded,
  status,
  selectedDevice,
  wsConnected,
  wakeLock,
  onExpand,
  onCollapse,
  onEnterFocusMode,
  onStatusUpdated,
  onToast,
}: MobileRemoteDockProps) {
  const [busyAction, setBusyAction] = useState<"toggle" | "stop" | null>(null);

  if (!visible && !expanded) return null;

  const isPlaying = status?.transport_state === "PLAYING";
  const badge = resolvePlaybackBadgeInfo(status?.transport_state, wsConnected);
  const title = status?.media?.title?.trim() || "当前投屏会话";
  const duration = Math.max(0, Math.floor(Number(status?.duration) || 0));
  const position = Math.max(0, Math.floor(Number(status?.position) || 0));

  const handleTogglePlay = async () => {
    triggerHaptic(12);
    setBusyAction("toggle");
    try {
      const next = isPlaying
        ? await remoteApi.pause()
        : await remoteApi.play();
      onStatusUpdated(next);
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setBusyAction(null);
    }
  };

  const handleStop = async () => {
    triggerHaptic(16);
    setBusyAction("stop");
    try {
      const next = await remoteApi.stop();
      onStatusUpdated(next);
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setBusyAction(null);
    }
  };

  if (expanded) {
    return (
      <div className="fixed inset-0 z-40 flex items-end justify-center p-3 pb-[env(safe-area-inset-bottom)] sm:p-5">
        <div
          className="fixed inset-0 bg-black/45 backdrop-blur-[2px]"
          onClick={onCollapse}
          aria-hidden="true"
        />
        <div className="relative z-10 mb-3 w-full max-w-lg sm:mb-0">
          <CompactRemoteCard
            status={status}
            selectedDevice={selectedDevice}
            wsConnected={wsConnected}
            wakeLock={wakeLock}
            onStatusUpdated={onStatusUpdated}
            onToast={onToast}
            onEnterFocusMode={onEnterFocusMode}
            onCollapse={onCollapse}
            className="shadow-2xl"
          />
        </div>
      </div>
    );
  }

  return (
    <div className="fixed inset-x-3 bottom-[calc(3.75rem+env(safe-area-inset-bottom))] z-40 mx-auto max-w-2xl select-none md:inset-x-6 md:bottom-4 lg:right-6 lg:left-66 lg:max-w-none">
      <div className="flex items-center gap-2.5 rounded-2xl border border-border bg-card/95 px-3.5 py-2 shadow-xl backdrop-blur-md">
        <button
          type="button"
          onClick={onExpand}
          className="flex min-w-0 flex-1 cursor-pointer items-center gap-2.5 text-left"
          aria-label="展开遥控器"
        >
          <span
            className={cn("size-2 shrink-0 rounded-full", badge.dotClass)}
          />
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-semibold text-foreground sm:text-sm">
              {title}
            </p>
            <p className="truncate text-[10px] text-muted-foreground tabular-nums sm:text-xs">
              {status?.device?.name || selectedDevice?.name || "投屏设备"} ·{" "}
              {badge.label}
              {duration > 0
                ? ` · ${formatDuration(position)} / ${formatDuration(duration)}`
                : ""}
            </p>
          </div>
          <ChevronUp className="size-4 shrink-0 text-muted-foreground" />
        </button>

        <div className="flex shrink-0 items-center gap-1.5">
          {onEnterFocusMode ? (
            <Button
              type="button"
              size="sm"
              variant="secondary"
              className="h-8 gap-1 rounded-full px-2.5 text-xs font-medium"
              onClick={() => {
                triggerHaptic(8);
                onEnterFocusMode();
              }}
              aria-label="进入专注遥控模式"
              title="专注遥控"
            >
              <Maximize2 className="size-3.5" />
              <span className="hidden lg:inline">专注遥控</span>
            </Button>
          ) : null}
          <Button
            type="button"
            size="icon-sm"
            variant="default"
            className="size-8 rounded-full"
            disabled={busyAction !== null}
            onClick={() => void handleTogglePlay()}
            aria-label={isPlaying ? "暂停" : "播放"}
            title={isPlaying ? "暂停" : "播放"}
          >
            {isPlaying ? (
              <Pause className="size-3.5 fill-current" />
            ) : (
              <Play className="ml-0.5 size-3.5 fill-current" />
            )}
          </Button>
          <Button
            type="button"
            size="icon-sm"
            variant="ghost"
            className="hidden size-8 rounded-full text-muted-foreground hover:bg-destructive/15 hover:text-destructive sm:inline-flex"
            disabled={busyAction !== null}
            onClick={() => void handleStop()}
            aria-label="停止投屏"
            title="停止投屏"
          >
            <Square className="size-3.5 fill-current" />
          </Button>
        </div>
      </div>
    </div>
  );
}
