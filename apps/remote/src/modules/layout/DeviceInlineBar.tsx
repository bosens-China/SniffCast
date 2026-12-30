import type { DlnaDevice } from "@sniffcast/shared";
import { ChevronDown, Loader2, Tv } from "lucide-react";
import { cn } from "@sniffcast/ui/utils";

interface DeviceInlineBarProps {
  selectedDevice: DlnaDevice | null;
  connected: boolean;
  scanning?: boolean;
  onOpenDrawer: () => void;
  variant?: "sidebar" | "compact";
}

export function DeviceInlineBar({
  selectedDevice,
  connected,
  scanning = false,
  onOpenDrawer,
  variant = "sidebar",
}: DeviceInlineBarProps) {
  const isReady = Boolean(selectedDevice && connected);
  const showScanning = !selectedDevice && scanning;
  const dotClass = isReady
    ? "bg-emerald-500"
    : selectedDevice || showScanning
      ? "bg-amber-500"
      : "bg-muted-foreground/60";

  if (variant === "compact") {
    return (
      <button
        type="button"
        onClick={onOpenDrawer}
        className="inline-flex h-9 min-w-0 max-w-full cursor-pointer items-center gap-1.5 rounded-full border border-border bg-muted/60 px-2.5 text-xs font-medium text-foreground transition-colors hover:bg-muted md:max-w-[220px]"
        title={isReady ? "管理与切换投屏设备" : "选择或配置投屏设备"}
        aria-label={selectedDevice ? `投屏设备：${selectedDevice.name}` : "选择投屏设备"}
      >
        <span className={cn("size-1.5 shrink-0 rounded-full", dotClass, showScanning && "animate-pulse")} />
        {showScanning ? (
          <Loader2 className="size-3.5 shrink-0 animate-spin text-muted-foreground" />
        ) : (
          <Tv className="size-3.5 shrink-0 text-muted-foreground" />
        )}
        <span className="truncate">
          {selectedDevice ? selectedDevice.name : showScanning ? "扫描设备..." : "选择设备"}
        </span>
        <ChevronDown className="size-3 shrink-0 text-muted-foreground" />
      </button>
    );
  }

  return (
    <button
      type="button"
      onClick={onOpenDrawer}
      className="flex w-full cursor-pointer items-center gap-2 rounded-xl border border-border bg-muted/40 px-2.5 py-2 text-left transition-colors hover:bg-muted/70"
      title={isReady ? "管理与切换投屏设备" : "选择或配置投屏设备"}
      aria-label={selectedDevice ? `投屏设备：${selectedDevice.name}` : "选择投屏设备"}
    >
      <span className={cn("size-2 shrink-0 rounded-full", dotClass, showScanning && "animate-pulse")} />
      {showScanning ? (
        <Loader2 className="size-3.5 shrink-0 animate-spin text-muted-foreground" />
      ) : (
        <Tv className="size-3.5 shrink-0 text-muted-foreground" />
      )}
      <div className="min-w-0 flex-1">
        <p className="truncate text-xs font-medium text-foreground">
          {selectedDevice ? selectedDevice.name : showScanning ? "正在扫描投屏设备..." : "未连接投屏设备"}
        </p>
        <p className="truncate text-[10px] text-muted-foreground">
          {isReady ? "已连接 · 点击切换" : showScanning ? "自动发现局域网电视" : "点击扫描或配置设备"}
        </p>
      </div>
      <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" />
    </button>
  );
}
