import {
  Cast,
  ChevronDown,
  Monitor,
  Moon,
  PanelRight,
  Settings,
  SlidersHorizontal,
  Sun,
  Tv,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { openSidePanelFromPopup } from "@/lib/bridge";
import { findCurrentTabSession } from "@/store/storeHelpers";
import { useAppStore } from "@/store/useAppStore";

interface HeaderBarProps {
  surface: "popup" | "sidepanel";
  tvPanelOpen: boolean;
  onToggleTvPanel: () => void;
}

const ACTIVE_PLAYBACK_STATES = new Set([
  "PLAYING",
  "PAUSED_PLAYBACK",
  "TRANSITIONING",
]);

export function HeaderBar({
  surface,
  tvPanelOpen,
  onToggleTvPanel,
}: HeaderBarProps) {
  const checkingGateway = useAppStore((s) => s.checkingGateway);
  const gatewayOnline = useAppStore((s) => s.gatewayOnline);
  const devices = useAppStore((s) => s.devices);
  const selectedDevice = useAppStore((s) => s.selectedDevice);
  const status = useAppStore((s) => s.status);
  const tabSnapshot = useAppStore((s) => s.tabSnapshot);
  const tabCastSessions = useAppStore((s) => s.tabCastSessions);
  const mockMode = useAppStore((s) => s.mockMode);
  const theme = useAppStore((s) => s.theme);
  const cycleTheme = useAppStore((s) => s.cycleTheme);
  const setSettingsOpen = useAppStore((s) => s.setSettingsOpen);
  const summonFloatingRemote = useAppStore((s) => s.summonFloatingRemote);

  const isConnected = gatewayOnline && Boolean(selectedDevice);
  const hasMultiDevices = devices.length > 1;
  const currentTabSession = findCurrentTabSession(
    tabCastSessions,
    tabSnapshot?.tabId
  );
  const hasActivePlayback =
    Boolean(currentTabSession) &&
    Boolean(status?.media?.url) &&
    ACTIVE_PLAYBACK_STATES.has((status?.transport_state || "").toUpperCase());

  const ThemeIcon =
    theme === "dark" ? Moon : theme === "light" ? Sun : Monitor;
  const themeTip =
    theme === "system"
      ? "主题：跟随系统（点击切换）"
      : theme === "dark"
        ? "主题：深色（点击切换）"
        : "主题：浅色（点击切换）";

  const tvPillTitle = !isConnected
    ? "点击扫描或配置投屏电视"
    : hasMultiDevices
      ? `已发现 ${devices.length} 台设备，点击切换或添加电视`
      : `已锁定设备：${selectedDevice?.name}（点击管理或添加更多设备）`;

  async function handleOpenSidePanel() {
    const ok = await openSidePanelFromPopup();
    if (ok) {
      window.close();
    }
  }

  return (
    <header className="flex items-center justify-between gap-1.5 border-b border-border bg-card/85 px-3 py-2 backdrop-blur-sm">
      <div className="flex items-center gap-2 min-w-0">
        <div className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-sky-500 to-emerald-500 text-white shadow-xs">
          <Cast className="size-4" />
        </div>
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <span className="text-sm font-semibold tracking-tight leading-none">
              SniffCast
            </span>
            {mockMode && (
              <Badge variant="warning" className="px-1.5 py-0 text-[9px]">
                预览
              </Badge>
            )}
          </div>
          <p className="mt-0.5 text-[10px] text-muted-foreground leading-none truncate">
            嗅探 · 磁力 · 4K 投屏
          </p>
        </div>
      </div>

      <div className="flex items-center gap-0.5 shrink-0">
        <button
          type="button"
          onClick={onToggleTvPanel}
          title={tvPillTitle}
          className={`inline-flex h-7 items-center gap-1 rounded-full border px-2 text-[11px] font-medium transition-colors cursor-pointer ${
            hasActivePlayback ? "max-w-[138px]" : "max-w-[156px]"
          } ${
            isConnected
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 hover:bg-emerald-500/15"
              : "border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-300 hover:bg-amber-500/15"
          } ${tvPanelOpen ? "ring-2 ring-ring/40" : ""}`}
        >
          <span
            className={`size-1.5 rounded-full shrink-0 ${
              isConnected ? "bg-emerald-500" : "bg-amber-500 animate-pulse"
            }`}
          />
          <Tv className="size-3 shrink-0" />
          <span className="truncate">
            {isConnected
              ? selectedDevice?.name
              : checkingGateway
                ? "连接中..."
                : "配置电视"}
          </span>
          {isConnected && hasMultiDevices && (
            <>
              <span className="shrink-0 text-[10px] opacity-80">
                · {devices.length}台
              </span>
              <ChevronDown className="size-3 shrink-0 opacity-75" />
            </>
          )}
        </button>

        {hasActivePlayback && (
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={() => void summonFloatingRemote()}
            title="呼出悬浮遥控器"
            className="relative text-emerald-600 dark:text-emerald-400 hover:bg-emerald-500/15 hover:text-emerald-700 dark:hover:text-emerald-300"
          >
            <SlidersHorizontal className="size-3.5" />
            <span className="absolute top-1 right-1 size-1.5 rounded-full bg-emerald-500" />
          </Button>
        )}

        <Button
          variant="ghost"
          size="icon-sm"
          onClick={() => void cycleTheme()}
          title={themeTip}
        >
          <ThemeIcon className="size-3.5" />
        </Button>

        {surface === "popup" && (
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={() => void handleOpenSidePanel()}
            title="在侧边栏打开（常驻）"
          >
            <PanelRight className="size-3.5" />
          </Button>
        )}

        <Button
          variant="ghost"
          size="icon-sm"
          onClick={() => setSettingsOpen(true)}
          title="网关与设备设置"
        >
          <Settings className="size-3.5" />
        </Button>
      </div>
    </header>
  );
}
