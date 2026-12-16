import { useState } from "react";
import type {
  PowerAction,
  PowerActionCapability,
  PowerStatus,
} from "@sniffcast/shared";
import {
  AlertTriangle,
  Clock,
  Loader2,
  MoonStar,
  Power,
  X,
} from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@sniffcast/ui/dialog";
import { cn } from "@sniffcast/ui/utils";
import {
  DEFAULT_POWER_DELAY_SECONDS,
  POWER_DELAY_PRESETS,
  formatClockTime,
  formatCountdown,
  formatDelayLabel,
  formatPlatformLabel,
} from "./helpers";
import type { ExecutedPowerNotice } from "./useHostPower";

interface HostPowerDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  status: PowerStatus | null;
  remainingSeconds: number;
  executedNotice: ExecutedPowerNotice | null;
  loading: boolean;
  busy: boolean;
  onSchedule: (action: PowerAction, delaySeconds: number) => Promise<boolean>;
  onCancel: () => Promise<boolean>;
}

export function HostPowerDialog({
  open,
  onOpenChange,
  status,
  remainingSeconds,
  executedNotice,
  loading,
  busy,
  onSchedule,
  onCancel,
}: HostPowerDialogProps) {
  const [delaySeconds, setDelaySeconds] = useState(DEFAULT_POWER_DELAY_SECONDS);
  const [confirmAction, setConfirmAction] =
    useState<PowerActionCapability | null>(null);

  const handleOpenChange = (nextOpen: boolean) => {
    if (!nextOpen) {
      setConfirmAction(null);
    }
    onOpenChange(nextOpen);
  };

  const handleConfirm = async () => {
    if (!confirmAction || busy) return;
    const ok = await onSchedule(confirmAction.action, delaySeconds);
    if (ok) {
      setConfirmAction(null);
    }
  };

  const pending = status?.pending ?? null;
  const actions = status?.actions ?? [];
  const platformLabel = status ? formatPlatformLabel(status.platform) : "";

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle className="flex items-center justify-between gap-2 pr-6">
            <span className="flex items-center gap-2">
              <Power className="size-4 text-primary" />
              <span>电脑电源控制</span>
            </span>
            {status ? (
              <Badge variant="secondary" className="px-2 py-0.5 text-[10px] font-medium">
                {platformLabel}
                {status.hostname ? ` · ${status.hostname}` : ""}
              </Badge>
            ) : null}
          </DialogTitle>
          <DialogDescription>
            远程让运行 SniffCast 网关的电脑定时休眠或关机，倒计时期间随时可取消。
          </DialogDescription>
        </DialogHeader>

        {loading && !status ? (
          <div className="flex items-center justify-center gap-2 py-8 text-xs text-muted-foreground">
            <Loader2 className="size-4 animate-spin" />
            <span>正在读取电脑电源能力...</span>
          </div>
        ) : !status ? (
          <div className="rounded-xl border border-border bg-muted/40 p-4 text-xs text-muted-foreground">
            暂无法读取网关电源状态，请确认电脑端 SniffCast 网关仍在运行。
          </div>
        ) : pending ? (
          <div className="flex flex-col gap-4">
            <div className="rounded-xl border border-amber-500/40 bg-muted/35 p-4 text-center">
              <div className="mx-auto mb-2 inline-flex items-center gap-1.5 rounded-full border border-border bg-card px-2.5 py-0.5 text-[11px] font-medium text-foreground">
                <span className="size-1.5 rounded-full bg-amber-500 animate-pulse" />
                <span>计划执行：{pending.label}</span>
              </div>
              <p className="font-mono text-3xl font-bold tracking-tight text-foreground tabular-nums">
                {formatCountdown(remainingSeconds)}
              </p>
              <p className="mt-1 text-[11px] text-muted-foreground">
                预计 {formatClockTime(pending.execute_at)} 执行 · 结束前可随时取消
              </p>
            </div>

            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => handleOpenChange(false)}
              >
                后台运行
              </Button>
              <Button
                type="button"
                variant="default"
                disabled={busy}
                onClick={() => void onCancel()}
              >
                {busy ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <X className="size-3.5" />
                )}
                取消计划
              </Button>
            </div>
          </div>
        ) : confirmAction ? (
          <div className="flex flex-col gap-4">
            <div className="space-y-2 rounded-xl border border-border bg-muted/35 p-4">
              <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
                <AlertTriangle className="size-4 shrink-0 text-amber-500" />
                <span>
                  确认在 {formatDelayLabel(delaySeconds)}后让电脑「{confirmAction.label}」？
                </span>
              </div>
              <p className="text-xs leading-relaxed text-muted-foreground">
                {confirmAction.action === "shutdown"
                  ? "关机将关闭所有运行中的程序，未保存的文档可能丢失；如需保留当前桌面现场，建议返回改用休眠。倒计时期间随时可取消。"
                  : "倒计时结束后将保存当前运行状态并进入低功耗断电或安全睡眠，倒计时期间随时可取消。"}
              </p>
            </div>

            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                disabled={busy}
                onClick={() => setConfirmAction(null)}
              >
                返回重选
              </Button>
              <Button
                type="button"
                variant={confirmAction.action === "shutdown" ? "destructive" : "default"}
                disabled={busy}
                onClick={() => void handleConfirm()}
              >
                {busy ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : confirmAction.action === "shutdown" ? (
                  <Power className="size-3.5" />
                ) : (
                  <MoonStar className="size-3.5" />
                )}
                确认{confirmAction.label}
              </Button>
            </div>
          </div>
        ) : (
          <div className="flex flex-col gap-4">
            {executedNotice ? (
              <div className="rounded-xl border border-border bg-muted/40 p-3 text-xs text-foreground">
                已向网关电脑发送「{executedNotice.label}」指令，设备即将离线。
              </div>
            ) : null}

            {status.last_error ? (
              <div className="rounded-xl border border-destructive/40 bg-destructive/10 p-3 text-xs leading-relaxed text-destructive">
                {status.last_error}
              </div>
            ) : null}

            {status.in_container ? (
              <div className="rounded-xl border border-border bg-muted/40 p-3 text-xs leading-relaxed text-muted-foreground">
                当前网关运行在 Docker 容器中，无法直接关机或休眠宿主机；如需远程控制电脑电源，请在宿主机直接运行网关。
              </div>
            ) : null}

            <div className="space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className="inline-flex items-center gap-1.5 font-medium text-foreground">
                  <Clock className="size-3.5 text-muted-foreground" />
                  延时执行
                </span>
                <span className="text-[11px] text-muted-foreground">
                  倒计时期间随时可取消
                </span>
              </div>
              <div className="grid grid-cols-5 gap-1.5">
                {POWER_DELAY_PRESETS.map((preset) => {
                  const active = delaySeconds === preset.seconds;
                  return (
                    <button
                      key={preset.seconds}
                      type="button"
                      onClick={() => setDelaySeconds(preset.seconds)}
                      className={cn(
                        "cursor-pointer rounded-lg border px-1.5 py-1.5 text-center text-[11px] font-medium transition-colors",
                        active
                          ? "border-primary bg-primary text-primary-foreground shadow-2xs"
                          : "border-border bg-card text-muted-foreground hover:bg-muted hover:text-foreground"
                      )}
                    >
                      {preset.label}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              {actions.map((cap) => {
                const isShutdown = cap.action === "shutdown";
                const Icon = isShutdown ? Power : MoonStar;
                return (
                  <button
                    key={cap.action}
                    type="button"
                    disabled={!cap.supported || busy}
                    onClick={() => setConfirmAction(cap)}
                    className={cn(
                      "flex flex-col items-start gap-2 rounded-xl border p-3.5 text-left transition-colors",
                      cap.supported
                        ? isShutdown
                          ? "cursor-pointer border-border bg-card hover:border-destructive/50 hover:bg-destructive/5"
                          : "cursor-pointer border-border bg-card hover:border-primary/50 hover:bg-muted/50"
                        : "cursor-not-allowed border-border/60 bg-muted/30 opacity-60"
                    )}
                  >
                    <div className="flex w-full items-center justify-between gap-2">
                      <span
                        className={cn(
                          "inline-flex size-8 items-center justify-center rounded-lg",
                          isShutdown
                            ? "bg-destructive/10 text-destructive"
                            : "bg-muted text-foreground"
                        )}
                      >
                        <Icon className="size-4" />
                      </span>
                      {!isShutdown && cap.supported ? (
                        <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">
                          推荐
                        </Badge>
                      ) : null}
                    </div>
                    <div className="space-y-0.5">
                      <p className="text-sm font-semibold text-foreground">
                        {cap.label}
                      </p>
                      <p className="text-[11px] leading-snug text-muted-foreground">
                        {cap.supported ? cap.description : cap.reason || "当前系统暂不支持"}
                      </p>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
