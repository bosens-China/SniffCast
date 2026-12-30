import {
  THEME_MODE_LABELS,
  type BrowserAuthStatus,
  type DlnaDevice,
  type ThemeMode,
} from "@sniffcast/shared";
import {
  Compass,
  History,
  Monitor,
  Moon,
  Power,
  Radio,
  Settings2,
  Sun,
} from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { cn } from "@sniffcast/ui/utils";
import { PwaInstallAction } from "@/modules/player/PwaStatusBar";
import type { PwaLifecycleState } from "@/modules/pwa/usePwaLifecycle";
import { DeviceInlineBar } from "./DeviceInlineBar";
import type { RemoteSection } from "./types";

interface DesktopSidebarProps {
  activeSection: RemoteSection;
  onSelectSection: (section: RemoteSection) => void;
  wsConnected: boolean;
  historyCount: number;
  selectedDevice: DlnaDevice | null;
  devicesConnected: boolean;
  scanningDevices?: boolean;
  authStatus: BrowserAuthStatus | null;
  themeMode: ThemeMode;
  onChangeTheme: (mode: ThemeMode) => void;
  onOpenDeviceDrawer: () => void;
  onOpenSettings: () => void;
  onOpenPower: () => void;
  powerBadgeText?: string;
  pwa: PwaLifecycleState;
  onToast: (message: string, isError?: boolean) => void;
}

const THEME_OPTIONS: Array<{
  mode: ThemeMode;
  label: string;
  Icon: typeof Sun;
}> = [
  { mode: "light", label: THEME_MODE_LABELS.light, Icon: Sun },
  { mode: "dark", label: THEME_MODE_LABELS.dark, Icon: Moon },
  { mode: "system", label: THEME_MODE_LABELS.system, Icon: Monitor },
];

export function DesktopSidebar({
  activeSection,
  onSelectSection,
  wsConnected,
  historyCount,
  selectedDevice,
  devicesConnected,
  scanningDevices,
  authStatus,
  themeMode,
  onChangeTheme,
  onOpenDeviceDrawer,
  onOpenSettings,
  onOpenPower,
  powerBadgeText,
  pwa,
  onToast,
}: DesktopSidebarProps) {
  const navItems: Array<{
    id: RemoteSection;
    label: string;
    Icon: typeof Compass;
    badge?: string;
  }> = [
    { id: "discover", label: "发现片源", Icon: Compass },
    {
      id: "history",
      label: "观看历史",
      Icon: History,
      badge:
        historyCount > 0 ? (historyCount > 99 ? "99+" : String(historyCount)) : undefined,
    },
  ];

  return (
    <aside className="sticky top-0 flex h-dvh w-60 shrink-0 flex-col justify-between border-r border-border bg-card/70 px-3.5 py-4">
      <div className="flex flex-col gap-5">
        <button
          type="button"
          onClick={() => onSelectSection("discover")}
          aria-label="返回首页"
          title="返回首页"
          className="flex w-full cursor-pointer items-center gap-2.5 rounded-xl px-1.5 py-1 text-left transition-colors hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <div className="relative flex size-8 shrink-0 items-center justify-center rounded-xl bg-primary text-primary-foreground shadow-2xs">
            <Radio className="size-4" />
            <span
              className={cn(
                "absolute -right-0.5 -bottom-0.5 size-2 rounded-full ring-2 ring-card",
                wsConnected ? "bg-emerald-500" : "bg-amber-500"
              )}
              title={wsConnected ? "网关实时连接正常" : "正在重连网关..."}
            />
          </div>
          <div className="min-w-0">
            <h1 className="truncate text-sm font-bold tracking-tight text-foreground">
              SniffCast 嗅投
            </h1>
            <p className="truncate text-[10px] text-muted-foreground">
              {wsConnected ? "网关已就绪" : "正在重连..."}
            </p>
          </div>
        </button>

        <nav className="flex flex-col gap-1" aria-label="主导航">
          {navItems.map(({ id, label, Icon, badge }) => {
            const active =
              activeSection === id || (id === "discover" && activeSection === "sniff");
            return (
              <button
                key={id}
                type="button"
                onClick={() => onSelectSection(id)}
                className={cn(
                  "flex cursor-pointer items-center justify-between rounded-xl px-3 py-2 text-xs font-medium transition-colors",
                  active
                    ? "bg-primary text-primary-foreground shadow-2xs"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground"
                )}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="size-4" />
                  <span>{label}</span>
                </span>
                {badge ? (
                  <span
                    className={cn(
                      "rounded-full px-1.5 py-0.5 text-[10px] tabular-nums",
                      active
                        ? "bg-primary-foreground/20 text-primary-foreground"
                        : "bg-muted text-muted-foreground"
                    )}
                  >
                    {badge}
                  </span>
                ) : null}
              </button>
            );
          })}
        </nav>
      </div>

      <div className="flex flex-col gap-2.5 border-t border-border pt-3">
        <DeviceInlineBar
          selectedDevice={selectedDevice}
          connected={devicesConnected}
          scanning={scanningDevices}
          onOpenDrawer={onOpenDeviceDrawer}
          variant="sidebar"
        />

        <PwaInstallAction
          canInstall={pwa.canInstall}
          isIos={pwa.isIos}
          isStandalone={pwa.isStandalone}
          onInstall={pwa.installApp}
          onToast={onToast}
          variant="sidebar"
        />

        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-8 w-full justify-between px-2.5 text-xs text-muted-foreground hover:text-foreground"
          onClick={onOpenPower}
        >
          <span className="inline-flex items-center gap-2">
            <Power className="size-3.5" />
            <span>电脑电源</span>
          </span>
          {powerBadgeText ? (
            <span className="inline-flex items-center gap-1 rounded-full bg-muted px-1.5 py-0.5 font-mono text-[10px] text-foreground tabular-nums">
              <span className="size-1.5 rounded-full bg-amber-500 animate-pulse" />
              {powerBadgeText}
            </span>
          ) : null}
        </Button>

        <div className="flex items-center justify-between gap-1.5">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="relative h-8 flex-1 justify-start gap-2 px-2.5 text-xs text-muted-foreground hover:text-foreground"
            onClick={onOpenSettings}
          >
            <Settings2 className="size-3.5" />
            <span>网关设置</span>
            {authStatus?.window_open ? (
              <span className="size-1.5 rounded-full bg-amber-500" />
            ) : null}
          </Button>

          <div
            role="group"
            aria-label="主题模式"
            className="inline-flex items-center rounded-lg border border-border bg-muted/60 p-0.5"
          >
            {THEME_OPTIONS.map(({ mode, label, Icon }) => {
              const active = themeMode === mode;
              return (
                <button
                  key={mode}
                  type="button"
                  title={`主题：${label}`}
                  aria-label={`主题：${label}`}
                  aria-pressed={active}
                  onClick={() => onChangeTheme(mode)}
                  className={cn(
                    "inline-flex size-6.5 cursor-pointer items-center justify-center rounded-md transition-colors",
                    active
                      ? "bg-card text-foreground shadow-2xs"
                      : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  <Icon className="size-3" />
                </button>
              );
            })}
          </div>
        </div>
      </div>
    </aside>
  );
}
