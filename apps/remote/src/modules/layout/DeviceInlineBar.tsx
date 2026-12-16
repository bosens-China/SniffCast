import { useState } from "react";
import type { DlnaDevice, PlaybackStatus } from "@sniffcast/shared";
import {
  ChevronDown,
  ChevronUp,
  Link2,
  SlidersHorizontal,
  Tv,
} from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { Input } from "@sniffcast/ui/input";
import { cn } from "@sniffcast/ui/utils";
import { remoteApi } from "@/modules/hooks/client";

interface DeviceManualConnectRowProps {
  onDevicesUpdated: (
    devices: DlnaDevice[],
    selected: DlnaDevice | null,
    connected: boolean
  ) => void;
  onStatusUpdated: (status: PlaybackStatus) => void;
  onOpenDrawer: () => void;
  onConnected?: () => void;
  onToast: (message: string, isError?: boolean) => void;
  stacked?: boolean;
}

export function DeviceManualConnectRow({
  onDevicesUpdated,
  onStatusUpdated,
  onOpenDrawer,
  onConnected,
  onToast,
  stacked = false,
}: DeviceManualConnectRowProps) {
  const [manualTarget, setManualTarget] = useState("");
  const [connecting, setConnecting] = useState(false);

  const handleManualConnect = async () => {
    const target = manualTarget.trim();
    if (!target) {
      onToast("请输入智能电视 IP 或描述 XML 地址", true);
      return;
    }
    setConnecting(true);
    try {
      const added = await remoteApi.addDevice(target);
      onDevicesUpdated(added.devices, added.selected, added.connected);
      if (added.device?.location) {
        const selected = await remoteApi.selectDevice(added.device.location);
        onStatusUpdated(selected.status);
        onToast(`已连接：${selected.selected.name}`);
      } else {
        onToast("已添加手动投屏设备");
      }
      setManualTarget("");
      onConnected?.();
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setConnecting(false);
    }
  };

  if (stacked) {
    return (
      <div className="mt-2 space-y-1.5 border-t border-border/70 pt-2">
        <Input
          type="text"
          value={manualTarget}
          onChange={(e) => setManualTarget(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") void handleManualConnect();
          }}
          placeholder="电视 IP 或 XML 地址"
          className="h-7.5 text-xs"
        />
        <div className="flex items-center gap-1.5">
          <Button
            type="button"
            size="sm"
            className="h-7 flex-1 text-xs"
            disabled={connecting}
            onClick={() => void handleManualConnect()}
          >
            <Link2 className="size-3" />
            {connecting ? "连接中..." : "手动连接"}
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-7 px-2 text-xs"
            onClick={onOpenDrawer}
          >
            扫描
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex items-center gap-1.5 rounded-xl border border-border bg-card p-2 shadow-xs">
      <Input
        type="text"
        value={manualTarget}
        onChange={(e) => setManualTarget(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") void handleManualConnect();
        }}
        placeholder="输入电视 IP 或 XML 地址（如 192.168.31.88）"
        className="h-8 min-w-0 flex-1 text-xs"
      />
      <Button
        type="button"
        size="sm"
        className="h-8 shrink-0 px-2.5 text-xs"
        disabled={connecting}
        onClick={() => void handleManualConnect()}
      >
        {connecting ? "连接中" : "连接"}
      </Button>
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="h-8 shrink-0 px-2 text-xs"
        onClick={() => {
          onConnected?.();
          onOpenDrawer();
        }}
      >
        管理
      </Button>
    </div>
  );
}

interface DeviceInlineBarProps {
  selectedDevice: DlnaDevice | null;
  connected: boolean;
  onDevicesUpdated: (
    devices: DlnaDevice[],
    selected: DlnaDevice | null,
    connected: boolean
  ) => void;
  onStatusUpdated: (status: PlaybackStatus) => void;
  onOpenDrawer: () => void;
  onToast: (message: string, isError?: boolean) => void;
  variant?: "sidebar" | "compact";
  expanded?: boolean;
  onToggleExpanded?: () => void;
}

export function DeviceInlineBar({
  selectedDevice,
  connected,
  onDevicesUpdated,
  onStatusUpdated,
  onOpenDrawer,
  onToast,
  variant = "sidebar",
  expanded: controlledExpanded,
  onToggleExpanded,
}: DeviceInlineBarProps) {
  const [localExpanded, setLocalExpanded] = useState(false);
  const isControlled = controlledExpanded !== undefined;
  const expanded = isControlled ? controlledExpanded : localExpanded;
  const toggleExpanded = () => {
    if (onToggleExpanded) {
      onToggleExpanded();
    } else {
      setLocalExpanded((v) => !v);
    }
  };

  const isReady = Boolean(selectedDevice && connected);

  if (variant === "compact") {
    return (
      <div className="flex min-w-0 items-center gap-1">
        <button
          type="button"
          onClick={isReady ? onOpenDrawer : toggleExpanded}
          aria-expanded={isReady ? undefined : expanded}
          className="inline-flex h-8 max-w-[168px] cursor-pointer items-center gap-1.5 rounded-full border border-border bg-muted/60 px-2.5 text-xs font-medium text-foreground transition-colors hover:bg-muted sm:max-w-[210px]"
          title={
            isReady
              ? "点击管理投屏设备"
              : "未自动连接设备，点击手动配置或管理"
          }
        >
          <span
            className={cn(
              "size-1.5 shrink-0 rounded-full",
              isReady
                ? "bg-emerald-500"
                : selectedDevice
                  ? "bg-amber-500"
                  : "bg-muted-foreground"
            )}
          />
          <Tv className="size-3.5 shrink-0 text-muted-foreground" />
          <span className="truncate">
            {selectedDevice ? selectedDevice.name : "未连接设备"}
          </span>
          {isReady ? (
            <ChevronDown className="size-3 shrink-0 text-muted-foreground" />
          ) : expanded ? (
            <ChevronUp className="size-3 shrink-0 text-muted-foreground" />
          ) : (
            <ChevronDown className="size-3 shrink-0 text-muted-foreground" />
          )}
        </button>

        {!isReady ? (
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            className="size-8 shrink-0 text-muted-foreground hover:text-foreground"
            onClick={onOpenDrawer}
            title="打开设备管理抽屉"
            aria-label="打开设备管理抽屉"
          >
            <SlidersHorizontal className="size-3.5" />
          </Button>
        ) : null}
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-border bg-muted/40 p-2">
      <div className="flex items-center justify-between gap-1.5">
        <button
          type="button"
          onClick={isReady ? onOpenDrawer : toggleExpanded}
          aria-expanded={isReady ? undefined : expanded}
          className="flex min-w-0 flex-1 cursor-pointer items-center gap-2 rounded-lg px-1.5 py-1 text-left transition-colors hover:bg-muted/70"
          title={isReady ? "打开设备管理抽屉" : "展开手动配置或打开设备管理"}
        >
          <span
            className={cn(
              "size-2 shrink-0 rounded-full",
              isReady
                ? "bg-emerald-500"
                : selectedDevice
                  ? "bg-amber-500"
                  : "bg-muted-foreground/50"
            )}
          />
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-medium text-foreground">
              {selectedDevice ? selectedDevice.name : "未连接投屏设备"}
            </p>
            <p className="truncate text-[10px] text-muted-foreground">
              {isReady
                ? "已连接 · 点击管理"
                : "未发现设备 · 点击手动配置"}
            </p>
          </div>
          {!isReady ? (
            expanded ? (
              <ChevronUp className="size-3.5 shrink-0 text-muted-foreground" />
            ) : (
              <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" />
            )
          ) : null}
        </button>

        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          className="size-7 shrink-0 text-muted-foreground hover:text-foreground"
          onClick={onOpenDrawer}
          title="打开设备管理抽屉"
          aria-label="打开设备管理抽屉"
        >
          <SlidersHorizontal className="size-3.5" />
        </Button>
      </div>

      {expanded && !isReady ? (
        <DeviceManualConnectRow
          stacked
          onDevicesUpdated={onDevicesUpdated}
          onStatusUpdated={onStatusUpdated}
          onOpenDrawer={onOpenDrawer}
          onConnected={() => setLocalExpanded(false)}
          onToast={onToast}
        />
      ) : null}
    </div>
  );
}
