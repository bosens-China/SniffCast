import type { HistoryItem, PlaybackStatus } from "@sniffcast/shared";
import { History, RefreshCw } from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@sniffcast/ui/dialog";
import { cn } from "@sniffcast/ui/utils";
import { HistoryList } from "@/modules/components/HistoryList";

interface HistoryDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  items: HistoryItem[];
  refreshing: boolean;
  onRefresh: () => void;
  onResumed: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function HistoryDialog({
  open,
  onOpenChange,
  items,
  refreshing,
  onRefresh,
  onResumed,
  onToast,
}: HistoryDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <div className="flex items-center justify-between gap-2 pr-6">
            <DialogTitle className="flex items-center gap-2">
              <History className="size-4 text-primary" />
              <span>播放历史与断点续播</span>
            </DialogTitle>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-7 px-2 text-xs"
              onClick={onRefresh}
              disabled={refreshing}
            >
              <RefreshCw
                className={cn("size-3.5", refreshing && "animate-spin")}
              />
              刷新
            </Button>
          </div>
          <DialogDescription>
            点击续播可从上次记录的播放进度继续投屏。
          </DialogDescription>
        </DialogHeader>

        <div className="max-h-[60vh] overflow-y-auto pr-0.5">
          <HistoryList
            items={items}
            layout="grid"
            onRefresh={onRefresh}
            onResumed={(st) => {
              onResumed(st);
              onOpenChange(false);
            }}
            onToast={onToast}
          />
        </div>
      </DialogContent>
    </Dialog>
  );
}
