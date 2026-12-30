import { useState } from "react";
import { ChevronDown, History, Loader2, RotateCcw, Trash2 } from "lucide-react";
import {
  formatDuration,
  formatHistorySourceLabel,
  type ActiveCastJob,
  type HistoryItem,
} from "@sniffcast/shared";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { cn } from "@sniffcast/ui/utils";

interface SettingsHistorySectionProps {
  history: HistoryItem[];
  hasSelectedDevice: boolean;
  busyAction: string | null;
  activeCastJob: ActiveCastJob | null;
  isAnyCasting: boolean;
  onResume: (item: HistoryItem) => void;
  onDelete: (id: string) => void;
}

export function SettingsHistorySection({
  history,
  hasSelectedDevice,
  busyAction,
  activeCastJob,
  isAnyCasting,
  onResume,
  onDelete,
}: SettingsHistorySectionProps) {
  const [open, setOpen] = useState(false);

  return (
    <div className="rounded-xl border border-border overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-2 px-2.5 py-2 text-left hover:bg-muted/40 transition-colors cursor-pointer"
      >
        <span className="flex items-center gap-1.5 text-xs font-medium">
          <History className="size-3.5 text-muted-foreground" />
          最近播放历史（断点续播）
        </span>
        <div className="flex items-center gap-1.5 shrink-0">
          <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
            {history.length} 条
          </Badge>
          <ChevronDown
            className={cn(
              "size-3.5 text-muted-foreground transition-transform",
              open && "rotate-180"
            )}
          />
        </div>
      </button>

      {open && (
        <div className="border-t border-border/70 px-2.5 py-2">
          {history.length === 0 ? (
            <div className="rounded-lg border border-dashed border-border py-3 text-center text-[11px] text-muted-foreground">
              暂无播放历史
            </div>
          ) : (
            <div className="max-h-36 overflow-y-auto space-y-1.5 pr-0.5">
              {history.slice(0, 10).map((item) => {
                const isResuming =
                  busyAction === item.id ||
                  (isAnyCasting && activeCastJob?.targetKey === item.id);
                return (
                  <div
                    key={item.id}
                    className="flex items-center justify-between gap-2 rounded-lg border border-border/80 bg-muted/30 px-2 py-1"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-[11px] font-medium">
                        {item.title}
                      </p>
                      <p className="text-[10px] text-muted-foreground tabular-nums truncate">
                        上次看到 {formatDuration(item.position)}
                        {item.duration > 0
                          ? ` / ${formatDuration(item.duration)}`
                          : ""}
                        {" · "}
                        {formatHistorySourceLabel(item.source_type)}
                      </p>
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      <Button
                        size="sm"
                        variant="secondary"
                        className="h-6 px-2 text-[11px]"
                        disabled={!hasSelectedDevice || isResuming || isAnyCasting}
                        onClick={() => onResume(item)}
                      >
                        {isResuming ? (
                          <Loader2 className="size-3 animate-spin" />
                        ) : (
                          <RotateCcw className="size-3" />
                        )}
                        续播
                      </Button>
                      <Button
                        size="icon-sm"
                        variant="ghost"
                        className="size-6"
                        onClick={() => onDelete(item.id)}
                        title="删除记录"
                      >
                        <Trash2 className="size-3 text-muted-foreground hover:text-destructive" />
                      </Button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
