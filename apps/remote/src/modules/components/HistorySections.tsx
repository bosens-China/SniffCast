import type { HistoryItem, PlaybackStatus } from "@sniffcast/shared";
import { History, RefreshCw } from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { cn } from "@sniffcast/ui/utils";
import { HistoryList } from "./HistoryList";

interface ContinueWatchingSectionProps {
  items: HistoryItem[];
  refreshing?: boolean;
  onRefresh: () => void;
  onOpenAll: () => void;
  onResumed: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function ContinueWatchingSection({
  items,
  refreshing = false,
  onRefresh,
  onOpenAll,
  onResumed,
  onToast,
}: ContinueWatchingSectionProps) {
  if (items.length === 0) return null;

  return (
    <section className="flex flex-col gap-2.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground sm:text-sm">
          <History className="size-4 text-muted-foreground" />
          <span>继续观看</span>
        </div>
        <div className="flex items-center gap-1">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 px-2 text-xs text-muted-foreground"
            onClick={onOpenAll}
          >
            全部 ({items.length})
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            className="size-7 text-muted-foreground"
            onClick={onRefresh}
            disabled={refreshing}
            aria-label="刷新播放历史"
            title="刷新播放历史"
          >
            <RefreshCw
              className={cn("size-3.5", refreshing && "animate-spin")}
            />
          </Button>
        </div>
      </div>
      <HistoryList
        items={items}
        layout="showcase"
        maxItems={5}
        onRefresh={onRefresh}
        onResumed={onResumed}
        onToast={onToast}
      />
    </section>
  );
}
