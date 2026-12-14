import { useState } from "react";
import {
  formatDuration,
  type HistoryItem,
  type PlaybackStatus,
} from "@sniffcast/shared";
import { Play, Trash2 } from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { remoteApi } from "@/modules/hooks/client";

interface HistoryListProps {
  items: HistoryItem[];
  onRefresh: () => void;
  onResumed: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
  maxItems?: number;
}

export function HistoryList({
  items,
  onRefresh,
  onResumed,
  onToast,
  maxItems,
}: HistoryListProps) {
  const [busyId, setBusyId] = useState<string | null>(null);
  const visibleItems =
    maxItems && maxItems > 0 ? items.slice(0, maxItems) : items;

  const handleResume = async (item: HistoryItem) => {
    setBusyId(item.id);
    try {
      const status = await remoteApi.castDirect({
        url: item.url,
        title: item.title,
        subtitle_url: item.subtitle_url ?? null,
        source_type: item.source_type || "direct",
        start_position: item.position || 0,
      });
      onResumed(status);
      onToast(`正在续播：${item.title || item.url}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (item: HistoryItem) => {
    setBusyId(item.id);
    try {
      await remoteApi.deleteHistory(item.id);
      onRefresh();
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setBusyId(null);
    }
  };

  if (visibleItems.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-border py-6 text-center text-xs text-muted-foreground">
        暂无播放记录
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-2">
      {visibleItems.map((item) => {
        const isBusy = busyId === item.id;
        return (
          <div
            key={item.id}
            className="flex items-center justify-between gap-2.5 rounded-xl border border-border bg-muted/45 px-3 py-2"
          >
            <div className="min-w-0 flex-1">
              <div
                className="truncate text-xs font-medium text-foreground"
                title={item.title || item.url}
              >
                {item.title || item.url}
              </div>
              <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground tabular-nums">
                <span>
                  上次看到 {formatDuration(item.position)}
                  {item.duration > 0 ? ` / ${formatDuration(item.duration)}` : ""}
                </span>
                <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">
                  {item.source_type || "direct"}
                </Badge>
              </div>
            </div>

            <div className="flex shrink-0 items-center gap-1">
              <Button
                type="button"
                size="sm"
                className="h-7 px-2.5 text-xs"
                disabled={isBusy}
                onClick={() => void handleResume(item)}
              >
                <Play className="size-3" />
                续播
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                className="size-7 text-muted-foreground hover:bg-destructive/15 hover:text-destructive"
                aria-label="删除记录"
                title="删除记录"
                disabled={isBusy}
                onClick={() => void handleDelete(item)}
              >
                <Trash2 className="size-3.5" />
              </Button>
            </div>
          </div>
        );
      })}
    </div>
  );
}
