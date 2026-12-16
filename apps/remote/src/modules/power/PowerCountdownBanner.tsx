import type { ScheduledPowerTask } from "@sniffcast/shared";
import { Loader2, MoonStar, Power, X } from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { formatClockTime, formatCountdown } from "./helpers";
import type { ExecutedPowerNotice } from "./useHostPower";

interface PowerCountdownBannerProps {
  pending: ScheduledPowerTask | null;
  remainingSeconds: number;
  executedNotice: ExecutedPowerNotice | null;
  busy: boolean;
  onCancel: () => Promise<boolean>;
  onOpenDialog: () => void;
  onDismissNotice: () => void;
}

export function PowerCountdownBanner({
  pending,
  remainingSeconds,
  executedNotice,
  busy,
  onCancel,
  onOpenDialog,
  onDismissNotice,
}: PowerCountdownBannerProps) {
  if (!pending && !executedNotice) return null;

  if (!pending && executedNotice) {
    return (
      <div
        role="status"
        className="mb-4 flex items-center justify-between gap-3 rounded-xl border border-border bg-card px-3.5 py-2.5 text-xs shadow-2xs"
      >
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="size-2 shrink-0 rounded-full bg-amber-500" />
          <p className="truncate font-medium text-foreground">
            已向网关电脑发送「{executedNotice.label}」指令，设备即将离线
          </p>
        </div>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className="h-7 shrink-0 px-2 text-xs text-muted-foreground hover:text-foreground"
          onClick={onDismissNotice}
        >
          <X className="size-3.5" />
          关闭
        </Button>
      </div>
    );
  }

  if (!pending) return null;

  const isShutdown = pending.action === "shutdown";
  const ActionIcon = isShutdown ? Power : MoonStar;
  const clockText = formatClockTime(pending.execute_at);

  return (
    <div
      role="status"
      aria-live="polite"
      className="mb-4 flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-amber-500/40 bg-card px-3.5 py-2.5 text-xs shadow-2xs"
    >
      <button
        type="button"
        onClick={onOpenDialog}
        className="flex min-w-0 flex-1 cursor-pointer items-center gap-2.5 text-left"
      >
        <span className="relative flex size-7 shrink-0 items-center justify-center rounded-lg bg-muted text-foreground">
          <ActionIcon className="size-3.5" />
          <span className="absolute -top-0.5 -right-0.5 size-2 rounded-full bg-amber-500 animate-pulse" />
        </span>
        <div className="min-w-0">
          <p className="truncate font-semibold text-foreground">
            电脑将在{" "}
            <span className="font-mono text-sm tabular-nums">
              {formatCountdown(remainingSeconds)}
            </span>{" "}
            后「{pending.label}」
          </p>
          <p className="truncate text-[11px] text-muted-foreground">
            {clockText ? `预计 ${clockText} 执行 · ` : ""}点击查看详情，执行前随时可取消
          </p>
        </div>
      </button>

      <Button
        type="button"
        size="sm"
        variant="outline"
        className="h-8 shrink-0 px-3 text-xs"
        disabled={busy}
        onClick={() => void onCancel()}
      >
        {busy ? <Loader2 className="size-3.5 animate-spin" /> : <X className="size-3.5" />}
        取消计划
      </Button>
    </div>
  );
}
