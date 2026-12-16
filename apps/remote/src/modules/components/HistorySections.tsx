import type { HistoryItem, PlaybackStatus } from "@sniffcast/shared";
import { History, RefreshCw } from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent, CardHeader } from "@sniffcast/ui/card";
import { cn } from "@sniffcast/ui/utils";
import { HistoryList } from "./HistoryList";

interface HistorySectionProps {
  items: HistoryItem[];
  refreshing?: boolean;
  onRefresh: () => void;
  onOpenAll: () => void;
  onResumed: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function MobileHistoryStrip({
  items,
  onRefresh,
  onOpenAll,
  onResumed,
  onToast,
}: HistorySectionProps) {
  if (items.length === 0) return null;

  return (
    <section className="flex flex-col gap-2 lg:hidden">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
          <History className="size-3.5 text-muted-foreground" />
          <span>继续观看</span>
        </div>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-7 px-2 text-xs text-muted-foreground"
          onClick={onOpenAll}
        >
          全部 ({items.length})
        </Button>
      </div>
      <HistoryList
        items={items}
        layout="strip"
        maxItems={8}
        onRefresh={onRefresh}
        onResumed={onResumed}
        onToast={onToast}
      />
    </section>
  );
}

export function SidebarHistoryCard({
  items,
  refreshing = false,
  onRefresh,
  onOpenAll,
  onResumed,
  onToast,
}: HistorySectionProps) {
  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
          <History className="size-4 text-muted-foreground" />
          <span>最近播放</span>
        </div>
        <div className="flex items-center gap-1">
          {items.length > 5 ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-7 px-2 text-xs text-muted-foreground"
              onClick={onOpenAll}
            >
              全部 ({items.length})
            </Button>
          ) : null}
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            className="size-7"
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
      </CardHeader>
      <CardContent>
        <HistoryList
          items={items}
          layout="row"
          maxItems={5}
          onRefresh={onRefresh}
          onResumed={onResumed}
          onToast={onToast}
        />
      </CardContent>
    </Card>
  );
}
