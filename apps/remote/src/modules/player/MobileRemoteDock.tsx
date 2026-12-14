import { useState } from "react";
import type { DlnaDevice, PlaybackStatus } from "@sniffcast/shared";
import { ChevronUp, Pause, Play } from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { cn } from "@sniffcast/ui/utils";
import { remoteApi } from "@/modules/hooks/client";
import { resolvePlaybackBadgeInfo } from "@/modules/sniff/helpers";
import { CompactRemoteCard } from "./CompactRemoteCard";

interface MobileRemoteDockProps {
  visible: boolean;
  expanded: boolean;
  status: PlaybackStatus | null;
  selectedDevice: DlnaDevice | null;
  wsConnected: boolean;
  onExpand: () => void;
  onCollapse: () => void;
  onStatusUpdated: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function MobileRemoteDock({
  visible,
  expanded,
  status,
  selectedDevice,
  wsConnected,
  onExpand,
  onCollapse,
  onStatusUpdated,
  onToast,
}: MobileRemoteDockProps) {
  const [toggling, setToggling] = useState(false);

  if (!visible && !expanded) return null;

  const isPlaying = status?.transport_state === "PLAYING";
  const badge = resolvePlaybackBadgeInfo(status?.transport_state, wsConnected);
  const title = status?.media?.title?.trim() || "当前投屏会话";

  const handleTogglePlay = async () => {
    setToggling(true);
    try {
      const next = isPlaying
        ? await remoteApi.pause()
        : await remoteApi.play();
      onStatusUpdated(next);
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setToggling(false);
    }
  };

  if (expanded) {
    return (
      <div className="fixed inset-0 z-40 flex items-end justify-center p-3 lg:hidden">
        <div
          className="fixed inset-0 bg-black/45 backdrop-blur-[2px]"
          onClick={onCollapse}
          aria-hidden="true"
        />
        <div className="relative z-10 w-full max-w-md">
          <CompactRemoteCard
            status={status}
            selectedDevice={selectedDevice}
            wsConnected={wsConnected}
            onStatusUpdated={onStatusUpdated}
            onToast={onToast}
            onCollapse={onCollapse}
            className="shadow-2xl"
          />
        </div>
      </div>
    );
  }

  return (
    <div className="fixed inset-x-3 bottom-3 z-40 mx-auto max-w-md lg:hidden">
      <div className="flex items-center gap-2 rounded-2xl border border-border bg-card/95 px-3 py-2 shadow-xl backdrop-blur-md">
        <button
          type="button"
          onClick={onExpand}
          className="flex min-w-0 flex-1 cursor-pointer items-center gap-2 text-left"
          aria-label="展开小遥控器"
        >
          <span
            className={cn("size-2 shrink-0 rounded-full", badge.dotClass)}
          />
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-semibold text-foreground">
              {title}
            </p>
            <p className="truncate text-[10px] text-muted-foreground">
              {status?.device?.name || selectedDevice?.name || "投屏设备"} ·{" "}
              {badge.label}
            </p>
          </div>
          <ChevronUp className="size-4 shrink-0 text-muted-foreground" />
        </button>

        <Button
          type="button"
          size="icon-sm"
          variant="default"
          className="size-8 shrink-0 rounded-full"
          disabled={toggling}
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
      </div>
    </div>
  );
}
