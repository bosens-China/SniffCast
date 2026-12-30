import { Loader2, Tv, X } from "lucide-react";
import { Button } from "@sniffcast/ui/button";

interface PendingCastBarProps {
  label: string;
  phase: "scanning" | "selecting";
  onCancel: () => void;
}

export function PendingCastBar({ label, phase, onCancel }: PendingCastBarProps) {
  const isScanning = phase === "scanning";
  return (
    <div
      role="status"
      className="mb-3 flex items-center justify-between gap-2 rounded-xl border border-border bg-muted/50 px-3 py-2 text-xs text-foreground"
    >
      <div className="flex min-w-0 items-center gap-2">
        {isScanning ? (
          <Loader2 className="size-3.5 shrink-0 animate-spin text-foreground" />
        ) : (
          <Tv className="size-3.5 shrink-0 text-muted-foreground" />
        )}
        <span className="truncate">
          {isScanning
            ? `正在搜索投屏设备，找到后自动投屏「${label}」...`
            : `选择或添加投屏设备后将自动投屏「${label}」`}
        </span>
      </div>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        className="h-7 shrink-0 px-2 text-xs text-muted-foreground hover:text-foreground"
        onClick={onCancel}
      >
        <X className="size-3.5" />
        取消
      </Button>
    </div>
  );
}
