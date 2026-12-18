import { type RefObject, useState } from "react";
import {
  THEME_MODE_LABELS,
  type BrowserAuthStatus,
  type DlnaDevice,
  type PlaybackStatus,
  type ThemeMode,
} from "@sniffcast/shared";
import {
  ClipboardPaste,
  Compass,
  History,
  Link2,
  Loader2,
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
import { Input } from "@sniffcast/ui/input";
import { cn } from "@sniffcast/ui/utils";
import { classifySmartInput, normalizeDirectInput } from "@/modules/catalog/helpers";
import { PwaInstallAction, WakeLockToggleButton } from "@/modules/player/PwaStatusBar";
import { canReadClipboard, readClipboardText, triggerHaptic } from "@/modules/pwa/helpers";
import type { PwaLifecycleState } from "@/modules/pwa/usePwaLifecycle";
import type { ScreenWakeLockState } from "@/modules/pwa/useScreenWakeLock";
import { DeviceInlineBar, DeviceManualConnectRow } from "./DeviceInlineBar";
import type { RemoteSection } from "./types";

interface TopCommandBarProps {
  activeSection: RemoteSection;
  onSelectSection: (section: RemoteSection) => void;
  wsConnected: boolean;
  sniffActive: boolean;
  historyCount: number;
  submitting: boolean;
  searching: boolean;
  selectedDevice: DlnaDevice | null;
  devicesConnected: boolean;
  authStatus: BrowserAuthStatus | null;
  themeMode: ThemeMode;
  onChangeTheme: (mode: ThemeMode) => void;
  onDevicesUpdated: (
    devices: DlnaDevice[],
    selected: DlnaDevice | null,
    connected: boolean
  ) => void;
  onStatusUpdated: (status: PlaybackStatus) => void;
  onOpenDeviceDrawer: () => void;
  onOpenSettings: () => void;
  onOpenPower: () => void;
  powerPending: boolean;
  showFocusRemote: boolean;
  onOpenFocusMode: () => void;
  pwa: PwaLifecycleState;
  wakeLock: ScreenWakeLockState;
  onSearchCatalog: (query: string) => Promise<void>;
  onStartSniff: (url: string) => Promise<unknown>;
  onToast: (message: string, isError?: boolean) => void;
  inputRef?: RefObject<HTMLInputElement | null>;
}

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

export function TopCommandBar(props: TopCommandBarProps) {
  const {
    activeSection, onSelectSection, wsConnected, sniffActive, historyCount,
    submitting, searching, selectedDevice, devicesConnected, authStatus,
    themeMode, onChangeTheme, onDevicesUpdated, onStatusUpdated,
    onOpenDeviceDrawer, onOpenSettings, onOpenPower, powerPending,
    showFocusRemote, onOpenFocusMode, pwa, wakeLock,
    onSearchCatalog, onStartSniff, onToast, inputRef,
  } = props;
  const [queryOrUrl, setQueryOrUrl] = useState("");
  const [deviceManualOpen, setDeviceManualOpen] = useState(false);
  const [pasting, setPasting] = useState(false);
  const intent = classifySmartInput(queryOrUrl);
  const deviceReady = Boolean(selectedDevice && devicesConnected);
  const submitBusy = intent === "url" ? submitting : searching;
  const ThemeIcon = THEME_ICON[themeMode];
  const clipboardSupported = canReadClipboard();
  const showPasteButton = clipboardSupported && !queryOrUrl;

  const submitValue = async (rawValue: string) => {
    const nextIntent = classifySmartInput(rawValue);
    if (nextIntent === "empty") return;
    if (nextIntent === "url") {
      if (submitting) return;
      onSelectSection("sniff");
      await onStartSniff(normalizeDirectInput(rawValue));
      return;
    }
    if (searching) return;
    onSelectSection("discover");
    await onSearchCatalog(rawValue.trim());
  };

  const handleSubmit = async () => {
    if (intent === "empty" || submitBusy) return;
    await submitValue(queryOrUrl);
  };

  const handlePaste = async () => {
    if (pasting) return;
    setPasting(true);
    try {
      const text = (await readClipboardText()).trim();
      if (!text) {
        onToast("剪贴板为空或未授权读取，请长按输入框手动粘贴", true);
        return;
      }
      setQueryOrUrl(text);
      await submitValue(text);
    } finally {
      setPasting(false);
    }
  };

  const actionLabel =
    intent === "url"
      ? submitting
        ? "提交中..."
        : "解析投屏"
      : searching
        ? "搜索中..."
        : "搜索";

  const tabletNavItems: Array<{
    id: RemoteSection;
    label: string;
    Icon: typeof Compass;
    spinning?: boolean;
    badge?: string;
  }> = [
    { id: "discover", label: "发现", Icon: Compass },
    {
      id: "sniff",
      label: "解析",
      Icon: sniffActive ? Loader2 : Link2,
      spinning: sniffActive,
    },
    {
      id: "history",
      label: "历史",
      Icon: History,
      badge:
        historyCount > 0 ? (historyCount > 99 ? "99+" : String(historyCount)) : undefined,
    },
  ];

  return (
    <header className="sticky top-0 z-30 border-b border-border/80 bg-background/90 pt-[env(safe-area-inset-top)] backdrop-blur-md">
      <div className="flex flex-col gap-2.5 px-3 py-2.5 sm:px-5 lg:px-6 lg:py-3">
        <div className="flex items-center justify-between gap-2 lg:hidden">
          <div className="flex min-w-0 items-center gap-2">
            <div className="relative flex size-8 shrink-0 items-center justify-center rounded-xl bg-primary text-primary-foreground shadow-2xs">
              <Radio className="size-4" />
              <span
                className={cn(
                  "absolute -right-0.5 -bottom-0.5 size-2 rounded-full ring-2 ring-background",
                  wsConnected ? "bg-emerald-500" : "bg-amber-500"
                )}
              />
            </div>
            <span className="hidden text-sm font-bold tracking-tight text-foreground sm:inline">
              SniffCast
            </span>
            <DeviceInlineBar
              selectedDevice={selectedDevice}
              connected={devicesConnected}
              onDevicesUpdated={onDevicesUpdated}
              onStatusUpdated={onStatusUpdated}
              onOpenDrawer={onOpenDeviceDrawer}
              onToast={onToast}
              variant="compact"
              expanded={deviceManualOpen && !deviceReady}
              onToggleExpanded={() => setDeviceManualOpen((v) => !v)}
            />
          </div>

          <div className="flex shrink-0 items-center gap-1">
            <nav
              aria-label="平板导航"
              className="hidden items-center rounded-lg border border-border bg-muted/60 p-0.5 md:inline-flex"
            >
              {tabletNavItems.map(({ id, label, Icon, spinning, badge }) => {
                const active = activeSection === id;
                return (
                  <button
                    key={id}
                    type="button"
                    aria-current={active ? "page" : undefined}
                    onClick={() => onSelectSection(id)}
                    className={cn(
                      "inline-flex cursor-pointer items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
                      active
                        ? "bg-card text-foreground shadow-2xs"
                        : "text-muted-foreground hover:text-foreground"
                    )}
                  >
                    <Icon className={cn("size-3", spinning && "animate-spin")} />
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

            {showFocusRemote ? (
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                className="size-8 text-muted-foreground hover:text-foreground"
                onClick={() => { triggerHaptic(8); onOpenFocusMode(); }}
                title="专注遥控模式"
                aria-label="专注遥控模式"
              >
                <Maximize2 className="size-4" />
              </Button>
            ) : null}

            <WakeLockToggleButton wakeLock={wakeLock} onToast={onToast} variant="icon" />

            <PwaInstallAction
              canInstall={pwa.canInstall}
              isIos={pwa.isIos}
              isStandalone={pwa.isStandalone}
              onInstall={pwa.installApp}
              onToast={onToast}
              variant="topbar"
            />

            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              className="relative size-8 text-muted-foreground hover:text-foreground"
              onClick={onOpenPower}
              title={powerPending ? "电脑电源（定时计划进行中）" : "电脑电源"}
              aria-label="电脑电源"
            >
              <Power className="size-4" />
              {powerPending ? (
                <span className="absolute top-1.5 right-1.5 size-1.5 rounded-full bg-amber-500 animate-pulse" />
              ) : null}
            </Button>

            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              className="relative size-8 text-muted-foreground hover:text-foreground"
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
              size="icon-sm"
              className="size-8"
              onClick={() => onChangeTheme(NEXT_THEME[themeMode])}
              title={`主题：${THEME_MODE_LABELS[themeMode]}`}
              aria-label="切换主题"
            >
              <ThemeIcon className="size-3.5" />
            </Button>
          </div>
        </div>

        {deviceManualOpen && !deviceReady ? (
          <div className="lg:hidden">
            <DeviceManualConnectRow
              onDevicesUpdated={onDevicesUpdated}
              onStatusUpdated={onStatusUpdated}
              onOpenDrawer={onOpenDeviceDrawer}
              onConnected={() => setDeviceManualOpen(false)}
              onToast={onToast}
            />
          </div>
        ) : null}

        <div className="flex items-center gap-2">
          <div className="relative flex flex-1 items-center">
            <span className="pointer-events-none absolute left-3 text-muted-foreground">
              {intent === "url" ? (
                <Link2 className="size-4" />
              ) : (
                <Search className="size-4" />
              )}
            </span>
            <Input
              ref={inputRef}
              type="text"
              value={queryOrUrl}
              onChange={(e) => setQueryOrUrl(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") void handleSubmit();
              }}
              placeholder="搜片名（如 沙丘），或粘贴网页视频 / YouTube / 磁力链接..."
              className={cn(
                "h-9.5 pl-9 text-xs sm:text-sm",
                showPasteButton ? "pr-16" : "pr-8"
              )}
              aria-label="搜索片名或输入视频链接"
            />
            {queryOrUrl ? (
              <button
                type="button"
                onClick={() => setQueryOrUrl("")}
                className="absolute right-2.5 cursor-pointer rounded p-0.5 text-muted-foreground hover:text-foreground"
                aria-label="清空输入"
              >
                <X className="size-3.5" />
              </button>
            ) : showPasteButton ? (
              <button
                type="button"
                disabled={pasting}
                onClick={() => void handlePaste()}
                className="absolute right-1.5 inline-flex h-6.5 cursor-pointer items-center gap-1 rounded-md border border-border bg-secondary px-2 text-[11px] font-medium text-secondary-foreground transition-colors hover:bg-secondary/80 disabled:opacity-50"
                title="从剪贴板粘贴并搜索或解析"
                aria-label="粘贴"
              >
                <ClipboardPaste className="size-3" />
                <span>粘贴</span>
              </button>
            ) : null}
          </div>

          <Button
            type="button"
            className="h-9.5 shrink-0 px-3.5 text-xs sm:px-4"
            disabled={intent === "empty" || submitBusy}
            onClick={() => void handleSubmit()}
          >
            {submitBusy ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : intent === "url" ? (
              <Link2 className="size-3.5" />
            ) : (
              <Search className="size-3.5" />
            )}
            <span>{actionLabel}</span>
          </Button>
        </div>
      </div>
    </header>
  );
}
