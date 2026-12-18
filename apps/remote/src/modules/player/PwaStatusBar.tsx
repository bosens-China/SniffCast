import { useEffect, useRef, useState } from "react";
import { Download, Lightbulb, RefreshCw, Share, Smartphone, X } from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@sniffcast/ui/dialog";
import { cn } from "@sniffcast/ui/utils";
import { triggerHaptic } from "@/modules/pwa/helpers";
import type { ScreenWakeLockState } from "@/modules/pwa/useScreenWakeLock";

interface PwaStatusBarProps {
  wsConnected: boolean;
  updateAvailable: boolean;
  onApplyUpdate: () => void;
  onDismissUpdate: () => void;
  onRetryConnection: () => void;
}

export function PwaStatusBar({
  wsConnected,
  updateAvailable,
  onApplyUpdate,
  onDismissUpdate,
  onRetryConnection,
}: PwaStatusBarProps) {
  const [graceElapsed, setGraceElapsed] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const wasConnectedRef = useRef(false);

  useEffect(() => {
    if (wsConnected) {
      wasConnectedRef.current = true;
      setRetrying(false);
    }
  }, [wsConnected]);

  useEffect(() => {
    const timer = window.setTimeout(() => setGraceElapsed(true), 1500);
    return () => window.clearTimeout(timer);
  }, []);

  const showOfflineBanner =
    !wsConnected && (graceElapsed || wasConnectedRef.current);

  if (!updateAvailable && !showOfflineBanner) return null;

  const handleRetry = () => {
    setRetrying(true);
    onRetryConnection();
    window.setTimeout(() => setRetrying(false), 1200);
  };

  return (
    <div className="mb-4 flex flex-col gap-2.5">
      {updateAvailable ? (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-border bg-card px-3.5 py-2.5 text-xs shadow-2xs"
        >
          <div className="flex min-w-0 items-center gap-2">
            <span className="size-2 shrink-0 rounded-full bg-emerald-500" />
            <p className="truncate font-medium text-foreground">
              发现新版遥控台
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <Button
              type="button"
              size="sm"
              variant="default"
              className="h-7 px-2.5 text-xs"
              onClick={onApplyUpdate}
            >
              <RefreshCw className="size-3" />
              立即刷新
            </Button>
            <Button
              type="button"
              size="icon-sm"
              variant="ghost"
              className="size-7 text-muted-foreground hover:text-foreground"
              onClick={onDismissUpdate}
              title="稍后提醒"
              aria-label="关闭更新提示"
            >
              <X className="size-3.5" />
            </Button>
          </div>
        </div>
      ) : null}

      {showOfflineBanner ? (
        <div
          role="status"
          aria-live="polite"
          className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-border bg-card px-3.5 py-2.5 text-xs shadow-2xs"
        >
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="size-2 shrink-0 animate-pulse rounded-full bg-amber-500" />
            <p className="min-w-0 leading-snug font-medium text-muted-foreground">
              正在重新连接网关… 若网关电脑已休眠，唤醒后将自动恢复
            </p>
          </div>
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="h-7 shrink-0 px-2.5 text-xs"
            disabled={retrying}
            onClick={handleRetry}
          >
            <RefreshCw className={cn("size-3", retrying && "animate-spin")} />
            立即重连
          </Button>
        </div>
      ) : null}
    </div>
  );
}

interface PwaInstallActionProps {
  canInstall: boolean;
  isIos: boolean;
  isStandalone: boolean;
  onInstall: () => Promise<"accepted" | "dismissed" | "unavailable">;
  onToast?: (message: string, isError?: boolean) => void;
  variant: "topbar" | "sidebar";
}

export function PwaInstallAction({
  canInstall,
  isIos,
  isStandalone,
  onInstall,
  onToast,
  variant,
}: PwaInstallActionProps) {
  const [iosGuideOpen, setIosGuideOpen] = useState(false);

  if (canInstall) {
    const handleInstall = async () => {
      const outcome = await onInstall();
      if (outcome === "accepted") {
        onToast?.("已添加到桌面应用");
      }
    };

    if (variant === "sidebar") {
      return (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-8 w-full justify-start gap-2 px-2.5 text-xs text-muted-foreground hover:text-foreground"
          onClick={() => void handleInstall()}
        >
          <Download className="size-3.5" />
          <span>安装应用</span>
        </Button>
      );
    }

    return (
      <Button
        type="button"
        variant="ghost"
        size="sm"
        className="h-8 gap-1 px-2 text-xs text-muted-foreground hover:text-foreground"
        onClick={() => void handleInstall()}
        title="安装为桌面应用"
        aria-label="安装应用"
      >
        <Download className="size-3.5" />
        <span className="hidden sm:inline">安装</span>
      </Button>
    );
  }

  if (!isIos || isStandalone) return null;

  return (
    <>
      {variant === "sidebar" ? (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-8 w-full justify-start gap-2 px-2.5 text-xs text-muted-foreground hover:text-foreground"
          onClick={() => setIosGuideOpen(true)}
        >
          <Smartphone className="size-3.5" />
          <span>添加到主屏幕</span>
        </Button>
      ) : (
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          className="size-8 text-muted-foreground hover:text-foreground"
          onClick={() => setIosGuideOpen(true)}
          title="添加到主屏幕"
          aria-label="添加到主屏幕"
        >
          <Smartphone className="size-4" />
        </Button>
      )}

      <Dialog open={iosGuideOpen} onOpenChange={setIosGuideOpen}>
        <DialogContent className="max-w-sm">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-sm">
              <Smartphone className="size-4" />
              <span>添加到主屏幕</span>
            </DialogTitle>
            <DialogDescription className="text-xs leading-relaxed">
              在 Safari 点击底部的{" "}
              <Share className="mx-0.5 inline size-3.5 align-text-bottom text-foreground" />{" "}
              「分享」按钮，选择「添加到主屏幕」，即可全屏作为固定遥控台使用。
            </DialogDescription>
          </DialogHeader>
        </DialogContent>
      </Dialog>
    </>
  );
}

interface WakeLockToggleButtonProps {
  wakeLock?: ScreenWakeLockState;
  onToast?: (message: string, isError?: boolean) => void;
  variant: "icon" | "compact-icon" | "pill" | "sidebar";
}

export function WakeLockToggleButton({
  wakeLock,
  onToast,
  variant,
}: WakeLockToggleButtonProps) {
  if (!wakeLock?.supported) return null;

  const active = wakeLock.enabled || wakeLock.active;
  const label = active ? "常亮已开" : "保持常亮";

  const handleToggle = async () => {
    triggerHaptic(8);
    const wasEnabled = wakeLock.enabled || wakeLock.active;
    const nextActive = await wakeLock.toggle();
    if (!wasEnabled && !nextActive) {
      onToast?.("当前无法开启屏幕常亮，请检查浏览器或省电模式限制", true);
      return;
    }
    if (nextActive) {
      onToast?.("已开启屏幕常亮");
      return;
    }
    onToast?.("已关闭屏幕常亮");
  };

  if (variant === "sidebar") {
    return (
      <Button
        type="button"
        variant="ghost"
        size="sm"
        className="h-8 w-full justify-between px-2.5 text-xs text-muted-foreground hover:text-foreground"
        onClick={() => void handleToggle()}
        aria-pressed={active}
      >
        <span className="inline-flex items-center gap-2">
          <Lightbulb className="size-3.5" />
          <span>{label}</span>
        </span>
        {active ? (
          <span className="size-1.5 rounded-full bg-emerald-500" />
        ) : null}
      </Button>
    );
  }

  if (variant === "pill") {
    return (
      <Button
        type="button"
        variant={active ? "secondary" : "outline"}
        size="sm"
        className="h-9 gap-1.5 rounded-xl px-3 text-xs font-medium"
        onClick={() => void handleToggle()}
        aria-pressed={active}
        title={active ? "关闭屏幕常亮" : "保持屏幕常亮"}
      >
        <span className="relative flex items-center">
          <Lightbulb className="size-3.5" />
          {active ? (
            <span className="absolute -top-0.5 -right-0.5 size-1.5 rounded-full bg-emerald-500" />
          ) : null}
        </span>
        <span className="hidden sm:inline">{label}</span>
      </Button>
    );
  }

  const isCompact = variant === "compact-icon";
  return (
    <Button
      type="button"
      variant={active ? "secondary" : "ghost"}
      size="icon-sm"
      className={cn(
        "relative shrink-0 text-muted-foreground hover:text-foreground",
        isCompact ? "size-7 rounded-lg" : "size-8"
      )}
      onClick={() => void handleToggle()}
      aria-pressed={active}
      title={active ? "常亮已开（点击关闭）" : "保持屏幕常亮"}
      aria-label={active ? "关闭屏幕常亮" : "保持屏幕常亮"}
    >
      <Lightbulb className={isCompact ? "size-3.5" : "size-4"} />
      {active ? (
        <span
          className={cn(
            "absolute size-1.5 rounded-full bg-emerald-500",
            isCompact ? "top-1 right-1" : "top-1.5 right-1.5"
          )}
        />
      ) : null}
    </Button>
  );
}
