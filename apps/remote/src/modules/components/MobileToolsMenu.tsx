import { useState } from "react";
import {
  THEME_MODE_LABELS,
  type BrowserAuthStatus,
  type ThemeMode,
} from "@sniffcast/shared";
import {
  Download,
  Lightbulb,
  Monitor,
  Moon,
  MoreHorizontal,
  Power,
  Settings2,
  Sun,
} from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@sniffcast/ui/sheet";
import { cn } from "@sniffcast/ui/utils";
import { triggerHaptic } from "@/modules/pwa/helpers";
import type { PwaLifecycleState } from "@/modules/pwa/usePwaLifecycle";
import type { ScreenWakeLockState } from "@/modules/pwa/useScreenWakeLock";

const THEME_OPTIONS: Array<{
  mode: ThemeMode;
  label: string;
  Icon: typeof Sun;
}> = [
  { mode: "light", label: THEME_MODE_LABELS.light, Icon: Sun },
  { mode: "dark", label: THEME_MODE_LABELS.dark, Icon: Moon },
  { mode: "system", label: THEME_MODE_LABELS.system, Icon: Monitor },
];

interface MobileToolsMenuProps {
  themeMode: ThemeMode;
  onChangeTheme: (mode: ThemeMode) => void;
  powerPending: boolean;
  authStatus: BrowserAuthStatus | null;
  onOpenPower: () => void;
  onOpenSettings: () => void;
  pwa: PwaLifecycleState;
  wakeLock: ScreenWakeLockState;
  onToast: (message: string, isError?: boolean) => void;
}

/** Phone thumb-zone Bottom Sheet for secondary tools (< 768px, conditionally mounted). */
export function MobileToolsMenu({
  themeMode,
  onChangeTheme,
  powerPending,
  authStatus,
  onOpenPower,
  onOpenSettings,
  pwa,
  wakeLock,
  onToast,
}: MobileToolsMenuProps) {
  const [open, setOpen] = useState(false);
  const wakeActive = wakeLock.active;
  const hasIndicator = powerPending || wakeActive || Boolean(authStatus?.window_open);

  const handleToggleWakeLock = async () => {
    triggerHaptic(10);
    const next = await wakeLock.toggle();
    if (!wakeActive && !next) onToast("当前无法开启常亮，请检查浏览器或省电设置", true);
    else onToast(next ? "已开启屏幕常亮" : "已关闭屏幕常亮");
  };

  const handleInstall = async () => {
    setOpen(false);
    if (pwa.canInstall) {
      const outcome = await pwa.installApp();
      if (outcome === "accepted") onToast("已添加到主屏幕");
      return;
    }
    if (pwa.isIos && !pwa.isStandalone) {
      onToast("在 Safari 点击底部分享按钮，选择「添加到主屏幕」");
    }
  };

  return (
    <div>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        className="relative size-10 text-muted-foreground hover:text-foreground"
        onClick={() => {
          triggerHaptic(8);
          setOpen(true);
        }}
        aria-expanded={open}
        aria-label="更多工具"
        title="更多工具"
      >
        <MoreHorizontal className="size-5" />
        {hasIndicator ? (
          <span
            className={cn(
              "absolute top-2 right-2 size-1.5 rounded-full",
              powerPending || authStatus?.window_open
                ? "animate-pulse bg-amber-500"
                : "bg-emerald-500"
            )}
          />
        ) : null}
      </Button>

      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent side="bottom" className="gap-3">
          <div className="mx-auto -mt-1 h-1 w-10 shrink-0 rounded-full bg-border" />
          <SheetHeader>
            <SheetTitle className="text-sm">遥控与网关工具</SheetTitle>
            <SheetDescription className="text-xs">
              快速切换外观、屏幕常亮、电脑电源或网关登录设置。
            </SheetDescription>
          </SheetHeader>

          <div className="flex flex-col gap-2">
            <button
              type="button"
              onClick={() => {
                setOpen(false);
                onOpenSettings();
              }}
              className="flex h-12 w-full cursor-pointer items-center justify-between rounded-xl border border-border bg-muted/35 px-3.5 text-sm font-medium text-foreground transition-colors active:bg-muted"
            >
              <span className="inline-flex items-center gap-2.5">
                <Settings2 className="size-4 text-muted-foreground" />
                网关与登录设置
              </span>
              {authStatus?.window_open ? (
                <span className="inline-flex items-center gap-1.5 text-xs text-amber-500">
                  <span className="size-1.5 animate-pulse rounded-full bg-amber-500" />
                  登录窗口打开中
                </span>
              ) : null}
            </button>

            <button
              type="button"
              onClick={() => {
                setOpen(false);
                onOpenPower();
              }}
              className="flex h-12 w-full cursor-pointer items-center justify-between rounded-xl border border-border bg-muted/35 px-3.5 text-sm font-medium text-foreground transition-colors active:bg-muted"
            >
              <span className="inline-flex items-center gap-2.5">
                <Power className="size-4 text-muted-foreground" />
                电脑定时电源
              </span>
              {powerPending ? (
                <span className="inline-flex items-center gap-1.5 text-xs text-amber-500">
                  <span className="size-1.5 animate-pulse rounded-full bg-amber-500" />
                  计划进行中
                </span>
              ) : null}
            </button>

            {wakeLock.supported ? (
              <button
                type="button"
                onClick={() => void handleToggleWakeLock()}
                className="flex h-12 w-full cursor-pointer items-center justify-between rounded-xl border border-border bg-muted/35 px-3.5 text-sm font-medium text-foreground transition-colors active:bg-muted"
              >
                <span className="inline-flex items-center gap-2.5">
                  <Lightbulb
                    className={cn(
                      "size-4",
                      wakeActive ? "text-emerald-500" : "text-muted-foreground"
                    )}
                  />
                  屏幕常亮
                </span>
                <span className="text-xs text-muted-foreground">
                  {wakeActive ? "已开启" : "已关闭"}
                </span>
              </button>
            ) : null}

            <div className="flex items-center justify-between rounded-xl border border-border bg-muted/35 px-3.5 py-2.5">
              <span className="text-sm font-medium text-foreground">外观主题</span>
              <div
                role="group"
                aria-label="主题模式"
                className="inline-flex items-center rounded-lg border border-border bg-background p-0.5"
              >
                {THEME_OPTIONS.map(({ mode, label, Icon }) => {
                  const active = themeMode === mode;
                  return (
                    <button
                      key={mode}
                      type="button"
                      aria-pressed={active}
                      onClick={() => {
                        triggerHaptic(6);
                        onChangeTheme(mode);
                      }}
                      className={cn(
                        "inline-flex h-8 cursor-pointer items-center gap-1 rounded-md px-2.5 text-xs font-medium transition-colors",
                        active
                          ? "bg-primary text-primary-foreground shadow-2xs"
                          : "text-muted-foreground hover:text-foreground"
                      )}
                    >
                      <Icon className="size-3.5" />
                      <span>{label}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            {!pwa.isStandalone && (pwa.canInstall || pwa.isIos) ? (
              <button
                type="button"
                onClick={() => void handleInstall()}
                className="flex h-12 w-full cursor-pointer items-center gap-2.5 rounded-xl border border-border bg-muted/35 px-3.5 text-sm font-medium text-foreground transition-colors active:bg-muted"
              >
                <Download className="size-4 text-muted-foreground" />
                添加到主屏幕
              </button>
            ) : null}
          </div>
        </SheetContent>
      </Sheet>
    </div>
  );
}
