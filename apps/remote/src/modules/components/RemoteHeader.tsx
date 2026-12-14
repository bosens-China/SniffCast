import {
  THEME_MODE_LABELS,
  type BrowserAuthStatus,
  type DlnaDevice,
  type ThemeMode,
} from "@sniffcast/shared";
import {
  ChevronDown,
  History,
  Monitor,
  Moon,
  Radio,
  Settings2,
  Sun,
  Tv,
} from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { cn } from "@sniffcast/ui/utils";

interface RemoteHeaderProps {
  selectedDevice: DlnaDevice | null;
  connected: boolean;
  wsConnected: boolean;
  authStatus: BrowserAuthStatus | null;
  themeMode: ThemeMode;
  onChangeTheme: (mode: ThemeMode) => void;
  onOpenDevices: () => void;
  onOpenHistory: () => void;
  onOpenSettings: () => void;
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

const NEXT_THEME: Record<ThemeMode, ThemeMode> = {
  system: "light",
  light: "dark",
  dark: "system",
};

export function RemoteHeader({
  selectedDevice,
  connected,
  wsConnected,
  authStatus,
  themeMode,
  onChangeTheme,
  onOpenDevices,
  onOpenHistory,
  onOpenSettings,
}: RemoteHeaderProps) {
  const currentTheme =
    THEME_OPTIONS.find((item) => item.mode === themeMode) ?? THEME_OPTIONS[2];
  const CurrentThemeIcon = currentTheme.Icon;

  return (
    <header className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-border bg-card px-3 py-2.5 shadow-2xs sm:px-4">
      <div className="flex min-w-0 items-center gap-2">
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

        <div className="hidden min-w-0 sm:block">
          <h1 className="truncate text-sm font-bold tracking-tight text-foreground">
            SniffCast 嗅投
          </h1>
        </div>

        <button
          type="button"
          onClick={onOpenDevices}
          className="inline-flex h-8 max-w-[178px] cursor-pointer items-center gap-1.5 rounded-full border border-border bg-muted/60 px-2.5 text-xs font-medium text-foreground transition-colors hover:bg-muted sm:max-w-[230px]"
          title="切换投屏设备或运行联调测试"
          aria-label="选择投屏设备"
        >
          <span
            className={cn(
              "size-1.5 shrink-0 rounded-full",
              selectedDevice && connected
                ? "bg-emerald-500"
                : selectedDevice
                  ? "bg-amber-500"
                  : "bg-muted-foreground"
            )}
          />
          <Tv className="size-3.5 shrink-0 text-muted-foreground" />
          <span className="truncate">
            {selectedDevice ? selectedDevice.name : "选择投屏设备"}
          </span>
          <ChevronDown className="size-3 shrink-0 text-muted-foreground" />
        </button>
      </div>

      <div className="flex shrink-0 items-center gap-1.5">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-8 px-2 text-xs text-muted-foreground hover:text-foreground"
          onClick={onOpenHistory}
          title="播放历史"
          aria-label="播放历史"
        >
          <History className="size-3.5" />
          <span className="hidden sm:inline">历史</span>
        </Button>

        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="relative h-8 px-2 text-xs text-muted-foreground hover:text-foreground"
          onClick={onOpenSettings}
          title="网关与登录设置"
          aria-label="设置"
        >
          <Settings2 className="size-3.5" />
          <span className="hidden sm:inline">设置</span>
          {authStatus?.window_open ? (
            <span className="absolute top-1.5 right-1.5 size-1.5 rounded-full bg-amber-500" />
          ) : null}
        </Button>

        <Button
          type="button"
          variant="outline"
          size="icon-sm"
          className="size-8 sm:hidden"
          onClick={() => onChangeTheme(NEXT_THEME[themeMode])}
          title={`主题：${currentTheme.label}（点击切换）`}
          aria-label={`切换主题，当前为${currentTheme.label}`}
        >
          <CurrentThemeIcon className="size-3.5" />
        </Button>

        <div
          role="group"
          aria-label="主题模式"
          className="hidden items-center rounded-lg border border-border bg-muted/60 p-0.5 sm:inline-flex"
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
                  "inline-flex h-6.5 cursor-pointer items-center justify-center gap-1 rounded-md px-2 text-[11px] font-medium transition-colors",
                  active
                    ? "bg-card text-foreground shadow-2xs"
                    : "text-muted-foreground hover:text-foreground"
                )}
              >
                <Icon className="size-3" />
                <span className="hidden md:inline">{label}</span>
              </button>
            );
          })}
        </div>
      </div>
    </header>
  );
}
