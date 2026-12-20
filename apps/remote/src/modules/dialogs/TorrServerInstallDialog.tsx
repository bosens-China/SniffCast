import { useCallback, useEffect, useRef, useState } from "react";
import { formatBytes, type TorrServerStatus } from "@sniffcast/shared";
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Download,
  Loader2,
  Magnet,
  RefreshCw,
} from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { cn } from "@sniffcast/ui/utils";
import { remoteApi } from "@/modules/hooks/client";
import { ResponsiveModal } from "@/modules/viewport/ResponsiveModal";
import { useViewport } from "@/modules/viewport/useViewport";

interface TorrServerInstallDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  status: TorrServerStatus | null;
  pendingLabel?: string;
  onStatusChange: (next: TorrServerStatus) => void;
  onReady: () => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function TorrServerInstallDialog({
  open,
  onOpenChange,
  status,
  pendingLabel,
  onStatusChange,
  onReady,
  onToast,
}: TorrServerInstallDialogProps) {
  const { isDesktop } = useViewport();
  const isTouch = !isDesktop;
  const [submitting, setSubmitting] = useState(false);
  const completedRef = useRef(false);
  const onReadyRef = useRef(onReady);

  useEffect(() => {
    onReadyRef.current = onReady;
  }, [onReady]);

  const fetchStatus = useCallback(async () => {
    try {
      const next = await remoteApi.getTorrServerStatus();
      onStatusChange(next);
      return next;
    } catch {
      return null;
    }
  }, [onStatusChange]);

  useEffect(() => {
    if (!open) {
      completedRef.current = false;
      return;
    }
    void fetchStatus();
  }, [open, fetchStatus]);

  const busy =
    submitting ||
    status?.status === "installing" ||
    status?.status === "starting";

  useEffect(() => {
    if (
      !open ||
      (status?.status !== "installing" && status?.status !== "starting")
    ) {
      return;
    }
    const timer = window.setInterval(() => {
      void fetchStatus();
    }, 800);
    return () => window.clearInterval(timer);
  }, [open, status?.status, fetchStatus]);

  useEffect(() => {
    if (!open || status?.status !== "ready" || completedRef.current) {
      return;
    }
    const timer = window.setTimeout(() => {
      completedRef.current = true;
      onReadyRef.current();
    }, 450);
    return () => window.clearTimeout(timer);
  }, [open, status?.status]);

  const handleStartInstall = async () => {
    setSubmitting(true);
    try {
      const next = await remoteApi.installTorrServer();
      onStatusChange(next);
      if (next.status === "error" && next.error) {
        onToast(next.error, true);
      }
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setSubmitting(false);
    }
  };

  const progressPct = Math.max(0, Math.min(100, status?.progress_pct ?? 0));
  const downloaded = status?.downloaded_bytes ?? 0;
  const total = status?.total_bytes ?? 0;
  const isReady = status?.status === "ready";
  const isError = status?.status === "error";
  const isUnsupported =
    status?.status === "unsupported" || status?.supported === false;

  return (
    <ResponsiveModal
      open={open}
      onOpenChange={(next) => {
        if (!busy) onOpenChange(next);
      }}
      title={
        <>
          <Magnet className="size-4 text-primary" />
          <span>{isTouch ? "准备磁力播放" : "初始化磁力播放组件"}</span>
        </>
      }
      description={
        isTouch
          ? "首次播放磁力资源需要下载一个小组件，网关会自动完成并继续播放。"
          : "默认不预装 TorrServer。首次使用磁力播放时，网关会根据当前电脑系统自动下载并启动，完成后自动继续播放。"
      }
    >
      <div className="min-w-0 space-y-3">
        {pendingLabel ? (
          <div className="break-words rounded-xl border border-border bg-muted/30 px-3 py-2 text-xs">
            <span className="text-muted-foreground">待播放资源：</span>
            <span className="font-medium text-foreground">{pendingLabel}</span>
          </div>
        ) : null}

        <div className="space-y-2 rounded-xl border border-border bg-muted/40 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="inline-flex items-center gap-1.5 font-medium text-foreground">
              <Cpu className="size-3.5 text-muted-foreground" />
              {isTouch ? "网关系统" : "检测到的网关系统"}
            </span>
            <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">
              {status?.platform_label || "正在检测..."}
            </Badge>
          </div>

          {!isTouch && status?.asset_name ? (
            <p className="break-all font-mono text-[11px] text-muted-foreground">
              目标程序：{status.asset_name}
              {status.version ? ` (${status.version})` : ""}
            </p>
          ) : null}
        </div>

        {busy || isReady ? (
          <div className="space-y-2 rounded-xl border border-border bg-card p-3">
            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="inline-flex min-w-0 items-center gap-1.5 font-medium text-foreground">
                {isReady ? (
                  <CheckCircle2 className="size-4 shrink-0 text-emerald-500" />
                ) : (
                  <Loader2 className="size-4 shrink-0 animate-spin text-foreground" />
                )}
                <span className="truncate">
                  {status?.stage || "正在初始化..."}
                </span>
              </span>
              <span className="shrink-0 text-[11px] text-muted-foreground tabular-nums">
                {progressPct.toFixed(0)}%
              </span>
            </div>

            <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
              <div
                className="h-full rounded-full bg-foreground transition-all duration-300"
                style={{ width: `${isReady ? 100 : Math.max(progressPct, 6)}%` }}
              />
            </div>

            {total > 0 ? (
              <p className="text-right text-[11px] text-muted-foreground tabular-nums">
                {formatBytes(downloaded)} / {formatBytes(total)}
              </p>
            ) : null}
          </div>
        ) : null}

        {isError || isUnsupported ? (
          <div className="flex items-start gap-2 rounded-xl border border-destructive/35 bg-destructive/5 p-3 text-xs text-destructive">
            <AlertTriangle className="mt-0.5 size-4 shrink-0" />
            <div className="min-w-0 space-y-1">
              <p className="break-words">
                {status?.error || status?.stage || "安装失败"}
              </p>
              {!isUnsupported ? (
                <p className="text-[11px] text-muted-foreground">
                  {isTouch
                    ? "如果下载较慢，可在网关电脑开启代理后重试。"
                    : "提示：安装包来自 GitHub，如直连较慢可在电脑开启代理后重试。"}
                </p>
              ) : null}
            </div>
          </div>
        ) : null}

        <div className="flex justify-end gap-2 pt-1">
          <Button
            type="button"
            variant="outline"
            disabled={busy}
            className={cn(isTouch && "h-10 flex-1 text-sm")}
            onClick={() => onOpenChange(false)}
          >
            稍后再说
          </Button>
          {!isReady && !isUnsupported ? (
            <Button
              type="button"
              disabled={busy}
              className={cn(isTouch && "h-10 flex-1 text-sm")}
              onClick={() => void handleStartInstall()}
            >
              {busy ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : isError ? (
                <RefreshCw className="size-3.5" />
              ) : (
                <Download className="size-3.5" />
              )}
              {busy ? "安装中..." : isError ? "重试安装" : "立即安装"}
            </Button>
          ) : null}
        </div>
      </div>
    </ResponsiveModal>
  );
}
