import {
  THEME_MODE_LABELS,
  type BrowserAuthStatus,
  type DlnaDevice,
  type ThemeMode,
} from "@sniffcast/shared";
import {
  Compass,
  History,
  Maximize2,
  Monitor,
  Moon,
  Power,
  Radio,
  Search,
  Settings2,
  Sun,
  X,
} from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { cn } from "@sniffcast/ui/utils";
import { MobileToolsMenu } from "@/modules/components/MobileToolsMenu";
import { PwaInstallAction, WakeLockToggleButton } from "@/modules/player/PwaStatusBar";
import { triggerHaptic } from "@/modules/pwa/helpers";
import type { PwaLifecycleState } from "@/modules/pwa/usePwaLifecycle";
import type { ScreenWakeLockState } from "@/modules/pwa/useScreenWakeLock";
import { DeviceInlineBar } from "../DeviceInlineBar";
import type { RemoteSection } from "../types";

const NEXT_THEME: Record<ThemeMode, ThemeMode> = {
  system: "light",
  light: "dark",
  dark: "system",
};
const THEME_ICON: Record<ThemeMode, typeof Sun> = {
  light: Sun,
  dark: Moon,
  system: Monitor,
};

interface TouchHeaderRowProps {
  isMobile: boolean;
  isTablet: boolean;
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
  powerPending: boolean;
  mobileSearchOpen: boolean;
  onToggleMobileSearch: () => void;
  showFocusRemote: boolean;
  onOpenFocusMode: () => void;
  pwa: PwaLifecycleState;
  wakeLock: ScreenWakeLockState;
  onToast: (message: string, isError?: boolean) => void;
}

/** Header row for phone (< 768px) and tablet (768..1023px). Never mounted on PC. */
export function TouchHeaderRow({
  isMobile,
  isTablet,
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
  powerPending,
  mobileSearchOpen,
  onToggleMobileSearch,
  showFocusRemote,
  onOpenFocusMode,
  pwa,
  wakeLock,
  onToast,
}: TouchHeaderRowProps) {
  const ThemeIcon = THEME_ICON[themeMode];
  const tabletNavItems: Array<{
    id: RemoteSection;
    label: string;
    Icon: typeof Compass;
    badge?: string;
  }> = [
    { id: "discover", label: "发现", Icon: Compass },
    {
      id: "history",
      label: "历史",
      Icon: History,
      badge:
        historyCount > 0 ? (historyCount > 99 ? "99+" : String(historyCount)) : undefined,
    },
  ];

  return (
    <div className="flex items-center justify-between gap-2">
      <div className="flex min-w-0 flex-1 items-center gap-2">
        <button
          type="button"
          onClick={() => onSelectSection("discover")}
          aria-label="返回首页"
          title="返回首页"
          className="flex shrink-0 cursor-pointer items-center gap-2 rounded-xl pr-1 text-left transition-opacity hover:opacity-85 active:scale-[0.98] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <div className="relative flex size-8 shrink-0 items-center justify-center rounded-xl bg-primary text-primary-foreground shadow-2xs">
            <Radio className="size-4" />
            <span
              className={cn(
                "absolute -right-0.5 -bottom-0.5 size-2 rounded-full ring-2 ring-background",
                wsConnected ? "bg-emerald-500" : "bg-amber-500"
              )}
            />
          </div>
          {isTablet ? (
            <span className="shrink-0 text-sm font-bold tracking-tight text-foreground">
              SniffCast
            </span>
          ) : null}
        </button>
        <DeviceInlineBar
          selectedDevice={selectedDevice}
          connected={devicesConnected}
          scanning={scanningDevices}
          onOpenDrawer={onOpenDeviceDrawer}
          variant="compact"
        />
      </div>

      <div className="flex shrink-0 items-center gap-1">
        {isTablet ? (
          <nav
            aria-label="平板导航"
            className="inline-flex items-center gap-1 rounded-lg border border-border bg-muted/50 p-1"
          >
            {tabletNavItems.map(({ id, label, Icon, badge }) => {
              const active =
                activeSection === id || (id === "discover" && activeSection === "sniff");
              return (
                <button
                  key={id}
                  type="button"
                  aria-current={active ? "page" : undefined}
                  onClick={() => onSelectSection(id)}
                  className={cn(
                    "inline-flex h-9 min-h-9 cursor-pointer items-center gap-1.5 rounded-md px-3 text-xs font-medium transition-colors sm:h-8 sm:min-h-8",
                    active
                      ? "bg-card text-foreground shadow-2xs"
                      : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  <Icon className="size-3.5" />
                  <span>{label}</span>
                  {badge ? (
                    <span className="rounded-full bg-muted px-1 text-[10px] text-muted-foreground tabular-nums">
                      {badge}
                    </span>
                  ) : null}
                </button>
              );
            })}
          </nav>
        ) : null}

        {isMobile ? (
          <Button
            type="button"
            variant={mobileSearchOpen ? "secondary" : "ghost"}
            size="icon"
            className="size-10 text-muted-foreground hover:text-foreground"
            onClick={onToggleMobileSearch}
            aria-label={mobileSearchOpen ? "收起搜索栏" : "展开搜索栏"}
            title="搜索影片或链接"
          >
            {mobileSearchOpen ? <X className="size-4" /> : <Search className="size-4" />}
          </Button>
        ) : null}

        {showFocusRemote ? (
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className={cn(
              "text-muted-foreground hover:text-foreground",
              isTablet ? "size-9" : "size-10"
            )}
            onClick={() => {
              triggerHaptic(8);
              onOpenFocusMode();
            }}
            title="专注遥控模式"
            aria-label="专注遥控模式"
          >
            <Maximize2 className="size-4" />
          </Button>
        ) : null}

        {isTablet ? (
          <>
            <div className="inline-flex items-center gap-1 [&_button]:min-h-9 [&_button]:min-w-9">
              <WakeLockToggleButton wakeLock={wakeLock} onToast={onToast} variant="icon" />
              <PwaInstallAction
                canInstall={pwa.canInstall}
                isIos={pwa.isIos}
                isStandalone={pwa.isStandalone}
                onInstall={pwa.installApp}
                onToast={onToast}
                variant="topbar"
              />
            </div>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="relative size-9 text-muted-foreground hover:text-foreground"
              onClick={onOpenPower}
              title={powerPending ? "电脑电源（定时计划进行中）" : "电脑电源"}
              aria-label="电脑电源"
            >
              <Power className="size-4" />
              {powerPending ? (
                <span className="absolute top-1.5 right-1.5 size-1.5 animate-pulse rounded-full bg-amber-500" />
              ) : null}
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="relative size-9 text-muted-foreground hover:text-foreground"
              onClick={onOpenSettings}
              title="网关设置"
              aria-label="网关设置"
            >
              <Settings2 className="size-4" />
              {authStatus?.window_open ? (
                <span className="absolute top-1.5 right-1.5 size-1.5 rounded-full bg-amber-500" />
              ) : null}
            </Button>
            <Button
              type="button"
              variant="outline"
              size="icon"
              className="size-9"
              onClick={() => onChangeTheme(NEXT_THEME[themeMode])}
              title={`主题：${THEME_MODE_LABELS[themeMode]}`}
              aria-label="切换主题"
            >
              <ThemeIcon className="size-4" />
            </Button>
          </>
        ) : null}

        {isMobile ? (
          <MobileToolsMenu
            themeMode={themeMode}
            onChangeTheme={onChangeTheme}
            powerPending={powerPending}
            authStatus={authStatus}
            onOpenPower={onOpenPower}
            onOpenSettings={onOpenSettings}
            pwa={pwa}
            wakeLock={wakeLock}
            onToast={onToast}
          />
        ) : null}
      </div>
    </div>
  );
}
