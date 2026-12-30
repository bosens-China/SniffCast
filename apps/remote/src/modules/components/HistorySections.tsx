import { useState } from "react";
import type {
  HistoryItem,
  PlaybackCatalogContext,
  PlaybackStatus,
} from "@sniffcast/shared";
import { History, RefreshCw, Trash2 } from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { cn } from "@sniffcast/ui/utils";
import type { RequireDeviceFn } from "@/modules/devices/helpers";
import { remoteApi } from "@/modules/hooks/client";
import { HistoryList, type ResumeOnlineHistoryPayload } from "./HistoryList";

interface ContinueWatchingSectionProps {
  items: HistoryItem[];
  refreshing?: boolean;
  hasSelectedDevice?: boolean;
  onRequireDevice?: RequireDeviceFn;
  onRefresh: () => void;
  onOpenAll: () => void;
  onResumed: (status: PlaybackStatus) => void;
  onOpenCatalogContext?: (ctx: PlaybackCatalogContext) => void;
  onResumeOnline?: (payload: ResumeOnlineHistoryPayload) => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function ContinueWatchingSection({
  items,
  refreshing = false,
  hasSelectedDevice,
  onRequireDevice,
  onRefresh,
  onOpenAll,
  onResumed,
  onOpenCatalogContext,
  onResumeOnline,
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
        hasSelectedDevice={hasSelectedDevice}
        onRequireDevice={onRequireDevice}
        layout="showcase"
        maxItems={4}
        onRefresh={onRefresh}
        onResumed={onResumed}
        onOpenCatalogContext={onOpenCatalogContext}
        onResumeOnline={onResumeOnline}
        onToast={onToast}
      />
    </section>
  );
}

interface HistoryPageSectionProps {
  items: HistoryItem[];
  refreshing: boolean;
  hasSelectedDevice?: boolean;
  onRequireDevice?: RequireDeviceFn;
  onRefresh: () => void;
  onResumed: (status: PlaybackStatus) => void;
  onOpenCatalogContext?: (ctx: PlaybackCatalogContext) => void;
  onResumeOnline?: (payload: ResumeOnlineHistoryPayload) => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function HistoryPageSection({
  items,
  refreshing,
  hasSelectedDevice,
  onRequireDevice,
  onRefresh,
  onResumed,
  onOpenCatalogContext,
  onResumeOnline,
  onToast,
}: HistoryPageSectionProps) {
  const [clearing, setClearing] = useState(false);

  const handleClearAll = async () => {
    if (clearing || items.length === 0) return;
    setClearing(true);
    try {
      await remoteApi.clearHistory();
      onRefresh();
      onToast("已清空全部观看历史");
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setClearing(false);
    }
  };

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold tracking-tight text-foreground">
            观看历史
          </h2>
          <p className="text-xs text-muted-foreground">
            跨设备同步保存的关键影片页与断点记录，点击卡片进入详情或一键续播。
          </p>
        </div>
        <div className="flex items-center gap-1.5">
          {items.length > 0 ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-9 gap-1.5 px-3 text-xs text-muted-foreground hover:text-destructive lg:h-8 lg:px-2.5"
              disabled={clearing || refreshing}
              onClick={() => void handleClearAll()}
            >
              <Trash2 className="size-3.5" />
              清空
            </Button>
          ) : null}
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-9 gap-1.5 px-3 text-xs lg:h-8 lg:px-2.5"
            disabled={refreshing || clearing}
            onClick={onRefresh}
          >
            <RefreshCw className={cn("size-3.5", refreshing && "animate-spin")} />
            刷新
          </Button>
        </div>
      </div>
      <HistoryList
        items={items}
        hasSelectedDevice={hasSelectedDevice}
        onRequireDevice={onRequireDevice}
        layout="grid"
        onRefresh={onRefresh}
        onResumed={onResumed}
        onOpenCatalogContext={onOpenCatalogContext}
        onResumeOnline={onResumeOnline}
        onToast={onToast}
      />
    </section>
  );
}
