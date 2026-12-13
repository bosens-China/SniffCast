import { useState } from "react";
import {
  formatDuration,
  type HistoryItem,
  type PlaybackStatus,
} from "@sniffcast/shared";
import { History, Play, RefreshCw, Trash2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { remoteApi } from "../client";

interface HistoryCardProps {
  items: HistoryItem[];
  refreshing: boolean;
  onRefresh: () => void;
  onResumed: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function HistoryCard({
  items,
  refreshing,
  onRefresh,
  onResumed,
  onToast,
}: HistoryCardProps) {
  const [busyId, setBusyId] = useState<string | null>(null);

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

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
          <History className="size-4 text-primary" />
          <span>最近播放（一键断点续播）</span>
        </div>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={onRefresh}
          disabled={refreshing}
        >
          <RefreshCw
            className={cn("size-3.5", refreshing && "animate-spin")}
          />
          刷新
        </Button>
      </CardHeader>

      <CardContent>
        {items.length === 0 ? (
          <div className="rounded-lg border border-dashed border-border py-6 text-center text-xs text-muted-foreground">
            暂无播放记录
          </div>
        ) : (
          <div className="flex flex-col gap-2">
            {items.map((item) => {
              const isBusy = busyId === item.id;
              return (
                <div
                  key={item.id}
                  className="flex items-center justify-between gap-2.5 rounded-xl border border-border bg-muted/50 px-3 py-2.5"
                >
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-xs font-medium text-foreground">
                      {item.title || item.url}
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground tabular-nums">
                      <span>
                        上次看到 {formatDuration(item.position)}
                        {item.duration > 0
                          ? ` / ${formatDuration(item.duration)}`
                          : ""}
                      </span>
                      <Badge variant="secondary" className="px-1.5 py-0">
                        {item.source_type || "direct"}
                      </Badge>
                    </div>
                  </div>

                  <div className="flex shrink-0 items-center gap-1.5">
                    <Button
                      type="button"
                      size="sm"
                      disabled={isBusy}
                      onClick={() => void handleResume(item)}
                    >
                      <Play className="size-3" />
                      续播
                    </Button>
                    <Button
                      type="button"
                      variant="destructive"
                      size="icon-sm"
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
        )}
      </CardContent>
    </Card>
  );
}
