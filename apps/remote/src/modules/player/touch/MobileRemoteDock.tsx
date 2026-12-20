import { useState } from "react";
import {
  formatDuration,
  type DlnaDevice,
  type PlaybackStatus,
} from "@sniffcast/shared";
import { ChevronUp, ListVideo, Maximize2, Pause, Play, Square } from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { Sheet, SheetContent, SheetTitle } from "@sniffcast/ui/sheet";
import { cn } from "@sniffcast/ui/utils";
import { remoteApi } from "@/modules/hooks/client";
import { triggerHaptic } from "@/modules/pwa/helpers";
import type { ScreenWakeLockState } from "@/modules/pwa/useScreenWakeLock";
import { resolvePlaybackBadgeInfo } from "@/modules/sniff/helpers";
import { useViewport } from "@/modules/viewport/useViewport";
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
  onOpenActiveDetail?: () => void;
  onStatusUpdated: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

/** Touch-first mini-player dock + Bottom Sheet remote (< 1024px, conditionally mounted). */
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
  onOpenActiveDetail,
  onStatusUpdated,
  onToast,
}: MobileRemoteDockProps) {
  const { isTablet } = useViewport();
  const [busyAction, setBusyAction] = useState<"toggle" | "stop" | null>(null);

  if (!visible && !expanded) return null;

  const isPlaying = status?.transport_state === "PLAYING";
  const badge = resolvePlaybackBadgeInfo(status?.transport_state, wsConnected);
  const title = status?.media?.title?.trim() || "当前投屏会话";
  const duration = Math.max(0, Math.floor(Number(status?.duration) || 0));
  const position = Math.max(0, Math.floor(Number(status?.position) || 0));
  const progressPct =
    duration > 0 ? Math.max(0, Math.min(100, Math.round((position / duration) * 100))) : 0;

  const handleTogglePlay = async () => {
    triggerHaptic(12);
    setBusyAction("toggle");
    try {
      const next = isPlaying ? await remoteApi.pause() : await remoteApi.play();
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

  return (
    <>
      <Sheet open={expanded} onOpenChange={(open) => { if (!open) onCollapse(); }}>
        <SheetContent
          side="bottom"
          className={cn("gap-2 px-3 pt-2.5", isTablet && "mx-auto max-w-2xl border-x px-5")}
        >
          <div className="mx-auto h-1 w-10 shrink-0 rounded-full bg-border" />
          <SheetTitle className="sr-only">投屏遥控器</SheetTitle>
          <CompactRemoteCard
            status={status}
            selectedDevice={selectedDevice}
            wsConnected={wsConnected}
            wakeLock={wakeLock}
            onStatusUpdated={onStatusUpdated}
            onToast={onToast}
            onEnterFocusMode={onEnterFocusMode}
            onOpenActiveDetail={onOpenActiveDetail}
            onCollapse={onCollapse}
            className="border-0 bg-transparent shadow-none"
          />
        </SheetContent>
      </Sheet>

      {visible && !expanded ? (
        <div
          className={cn(
            "fixed z-30 select-none",
            isTablet
              ? "inset-x-6 bottom-[calc(1rem+env(safe-area-inset-bottom))]"
              : "inset-x-0 bottom-[calc(3.25rem+env(safe-area-inset-bottom))]"
          )}
        >
          <div
            className={cn(
              "relative overflow-hidden border-t border-border bg-card/98 shadow-lg backdrop-blur-md",
              isTablet && "mx-auto max-w-2xl rounded-2xl border"
            )}
          >
            {duration > 0 ? (
              <div className="h-0.5 w-full bg-muted">
                <div
                  className="h-full bg-foreground/80 transition-[width] duration-300"
                  style={{ width: `${progressPct}%` }}
                />
              </div>
            ) : null}
            <div className={cn("flex items-center gap-2 py-2", isTablet ? "px-3.5" : "px-3")}>
              <button
                type="button"
                onClick={onExpand}
                className="flex min-h-10 min-w-0 flex-1 cursor-pointer items-center gap-2.5 text-left"
                aria-label="展开遥控器"
              >
                <span className={cn("size-2 shrink-0 rounded-full", badge.dotClass)} />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-xs font-semibold text-foreground sm:text-sm">
                    {title}
                  </p>
                  <p className="truncate text-[11px] text-muted-foreground tabular-nums">
                    {status?.device?.name || selectedDevice?.name || "投屏设备"} · {badge.label}
                    {duration > 0 ? ` · ${formatDuration(position)} / ${formatDuration(duration)}` : ""}
                  </p>
                </div>
                <ChevronUp className="size-4 shrink-0 text-muted-foreground" />
              </button>

              <div className="flex shrink-0 items-center gap-1.5">
                {onOpenActiveDetail ? (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className={cn(
                      "gap-1 rounded-full px-2.5 text-xs font-medium",
                      isTablet ? "h-9" : "h-10"
                    )}
                    onClick={() => {
                      triggerHaptic(8);
                      onOpenActiveDetail();
                    }}
                    aria-label="回到当前影片详情"
                    title="回到详情与选集"
                  >
                    <ListVideo className={isTablet ? "size-3.5" : "size-4"} />
                    {isTablet ? (
                      <span>
                        {(status?.catalog_context?.total_episodes ?? 0) > 1 ? "选集" : "详情"}
                      </span>
                    ) : null}
                  </Button>
                ) : null}
                {onEnterFocusMode ? (
                  <Button
                    type="button"
                    size="icon"
                    variant="secondary"
                    className={cn("rounded-full", isTablet ? "size-9" : "size-10")}
                    onClick={() => {
                      triggerHaptic(8);
                      onEnterFocusMode();
                    }}
                    aria-label="进入专注遥控模式"
                    title="专注遥控"
                  >
                    <Maximize2 className="size-4" />
                  </Button>
                ) : null}
                <Button
                  type="button"
                  size="icon"
                  variant="default"
                  className={cn("rounded-full", isTablet ? "size-9" : "size-10")}
                  disabled={busyAction !== null}
                  onClick={() => void handleTogglePlay()}
                  aria-label={isPlaying ? "暂停" : "播放"}
                  title={isPlaying ? "暂停" : "播放"}
                >
                  {isPlaying ? (
                    <Pause className="size-4 fill-current" />
                  ) : (
                    <Play className="ml-0.5 size-4 fill-current" />
                  )}
                </Button>
                {isTablet ? (
                  <Button
                    type="button"
                    size="icon"
                    variant="ghost"
                    className="size-9 rounded-full text-muted-foreground hover:bg-destructive/15 hover:text-destructive"
                    disabled={busyAction !== null}
                    onClick={() => void handleStop()}
                    aria-label="停止投屏"
                    title="停止投屏"
                  >
                    <Square className="size-3.5 fill-current" />
                  </Button>
                ) : null}
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
