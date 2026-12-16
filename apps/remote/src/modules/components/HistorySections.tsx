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
    <section className="flex flex-col gap-2">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
          <History className="size-3.5 text-muted-foreground" />
          <span>继续观看</span>
        </div>
        <div className="flex items-center gap-1">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-6.5 px-2 text-[11px] text-muted-foreground"
            onClick={onOpenAll}
          >
            全部 ({items.length})
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            className="size-6.5 text-muted-foreground"
            onClick={onRefresh}
            disabled={refreshing}
            aria-label="刷新观看历史"
            title="刷新观看历史"
          >
            <RefreshCw
              className={cn("size-3", refreshing && "animate-spin")}
            />
          </Button>
        </div>
      </div>
      <HistoryList
        items={items}
        layout="showcase"
        maxItems={4}
        onRefresh={onRefresh}
        onResumed={onResumed}
        onToast={onToast}
      />
    </section>
  );
}

interface HistoryPageSectionProps {
  items: HistoryItem[];
  refreshing: boolean;
  onRefresh: () => void;
  onResumed: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function HistoryPageSection({
  items,
  refreshing,
  onRefresh,
  onResumed,
  onToast,
}: HistoryPageSectionProps) {
  return (
    <section className="space-y-4">
      <div className="flex items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold tracking-tight text-foreground">
            观看历史
          </h2>
          <p className="text-xs text-muted-foreground">
            最近投屏与断点续播记录，点击卡片即可继续投向当前设备。
          </p>
        </div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="h-8 gap-1.5 text-xs"
          disabled={refreshing}
          onClick={onRefresh}
        >
          <RefreshCw className={cn("size-3.5", refreshing && "animate-spin")} />
          刷新
        </Button>
      </div>
      <HistoryList
        items={items}
        onRefresh={onRefresh}
        onResumed={onResumed}
        onToast={onToast}
      />
    </section>
  );
}
