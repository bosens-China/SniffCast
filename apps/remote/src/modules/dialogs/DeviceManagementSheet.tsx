import { useEffect, useState } from "react";
import {
  TEST_CAST_MODES,
  type DlnaDevice,
  type PlaybackStatus,
  type TestCastMode,
} from "@sniffcast/shared";
import {
  Check,
  Cpu,
  FlaskConical,
  Link2,
  Play,
  RefreshCw,
  Trash2,
  Tv,
} from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { Input } from "@sniffcast/ui/input";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@sniffcast/ui/sheet";
import { cn } from "@sniffcast/ui/utils";
import { remoteApi } from "@/modules/hooks/client";

function useIsMobileViewport(): boolean {
  const [isMobile, setIsMobile] = useState(() =>
    typeof window !== "undefined"
      ? window.matchMedia("(max-width: 767px)").matches
      : false
  );

  useEffect(() => {
    if (typeof window === "undefined") return;
    const mq = window.matchMedia("(max-width: 767px)");
    const onChange = (event: MediaQueryListEvent) => setIsMobile(event.matches);
    setIsMobile(mq.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  return isMobile;
}

interface DeviceManagementSheetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  devices: DlnaDevice[];
  selectedDevice: DlnaDevice | null;
  connected: boolean;
  onDevicesUpdated: (
    devices: DlnaDevice[],
    selected: DlnaDevice | null,
    connected: boolean
  ) => void;
  onStatusUpdated: (status: PlaybackStatus) => void;
  onCastSuccess: (status: PlaybackStatus) => void;
  onOpenCapabilities: () => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function DeviceManagementSheet({
  open,
  onOpenChange,
  devices,
  selectedDevice,
  connected,
  onDevicesUpdated,
  onStatusUpdated,
  onCastSuccess,
  onOpenCapabilities,
  onToast,
}: DeviceManagementSheetProps) {
  const isMobile = useIsMobileViewport();
  const [scanning, setScanning] = useState(false);
  const [selectingLocation, setSelectingLocation] = useState<string | null>(
    null
  );
  const [manualTarget, setManualTarget] = useState("");
  const [addingManual, setAddingManual] = useState(false);
  const [removingLocation, setRemovingLocation] = useState<string | null>(null);
  const [testingMode, setTestingMode] = useState<TestCastMode | null>(null);

  const handleScan = async () => {
    setScanning(true);
    try {
      const res = await remoteApi.scanDevices();
      onDevicesUpdated(res.devices, res.selected, res.connected);
      onToast(`发现 ${res.devices.length} 台 DLNA 设备`);
    } catch (err) {
      onToast(
        `扫描失败：${err instanceof Error ? err.message : String(err)}`,
        true
      );
    } finally {
      setScanning(false);
    }
  };

  const handleSelect = async (device: DlnaDevice) => {
    setSelectingLocation(device.location);
    try {
      const res = await remoteApi.selectDevice(device.location);
      onStatusUpdated(res.status);
      onToast(`已切换到 ${res.selected.name}`);
      onOpenChange(false);
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setSelectingLocation(null);
    }
  };

  const handleAddManual = async () => {
    const target = manualTarget.trim();
    if (!target) {
      onToast("请先输入设备描述 XML 地址或智能电视 IP", true);
      return;
    }
    setAddingManual(true);
    try {
      const added = await remoteApi.addDevice(target);
      onDevicesUpdated(added.devices, added.selected, added.connected);
      if (added.device?.location) {
        const selected = await remoteApi.selectDevice(added.device.location);
        onStatusUpdated(selected.status);
        onToast(`已添加并连接：${selected.selected.name}`);
      } else {
        onToast("已添加手动投屏设备");
      }
      setManualTarget("");
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setAddingManual(false);
    }
  };

  const handleRemoveManual = async (device: DlnaDevice) => {
    setRemovingLocation(device.location);
    try {
      const res = await remoteApi.removeDevice(device.location);
      onDevicesUpdated(res.devices, res.selected, res.connected);
      onToast(`已移除 ${device.name}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setRemovingLocation(null);
    }
  };

  const handleCastTest = async (mode: TestCastMode) => {
    setTestingMode(mode);
    onToast("正在准备测试视频并推向投屏设备...");
    try {
      const status = await remoteApi.castTest(mode);
      onCastSuccess(status);
      onOpenChange(false);
      onToast("测试视频已发出，请观察智能电视画面与字幕");
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setTestingMode(null);
    }
  };

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side={isMobile ? "bottom" : "right"}>
        <SheetHeader>
          <SheetTitle className="flex items-center gap-2">
            <Tv className="size-4 text-primary" />
            <span>投屏设备管理</span>
          </SheetTitle>
          <SheetDescription>
            扫描或手动配置局域网 DLNA 智能电视，查看解码能力或推送测试视频。
          </SheetDescription>
        </SheetHeader>

        <div className="flex flex-col gap-4">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-foreground">
              已发现设备 ({devices.length})
            </span>
            <div className="flex items-center gap-1.5">
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="h-7 px-2.5 text-xs"
                disabled={!selectedDevice}
                onClick={() => {
                  onOpenChange(false);
                  onOpenCapabilities();
                }}
              >
                <Cpu className="size-3.5" />
                解码能力
              </Button>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                className="h-7 px-2.5 text-xs"
                onClick={() => void handleScan()}
                disabled={scanning}
              >
                <RefreshCw
                  className={cn("size-3.5", scanning && "animate-spin")}
                />
                {scanning ? "扫描中..." : "扫描"}
              </Button>
            </div>
          </div>

          {devices.length === 0 ? (
            <div className="rounded-xl border border-dashed border-border bg-muted/35 px-3 py-5 text-center text-xs text-muted-foreground">
              未发现 DLNA 投屏设备，请确认智能电视已开机并与电脑处于同一局域网，或在下方手动配置。
            </div>
          ) : (
            <div className="max-h-64 space-y-1.5 overflow-y-auto pr-0.5">
              {devices.map((device) => {
                const isSelected = selectedDevice?.location === device.location;
                const isBusy =
                  selectingLocation === device.location ||
                  removingLocation === device.location;

                return (
                  <div
                    key={device.location}
                    className={cn(
                      "flex items-center justify-between gap-2 rounded-xl border px-3 py-2.5 transition-colors",
                      isSelected
                        ? "border-foreground/35 bg-muted/60"
                        : "border-border bg-card hover:bg-muted/35"
                    )}
                  >
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleSelect(device)}
                      className="flex min-w-0 flex-1 cursor-pointer items-center gap-2.5 text-left"
                    >
                      <span
                        className={cn(
                          "size-2 shrink-0 rounded-full",
                          isSelected && connected
                            ? "bg-emerald-500"
                            : isSelected
                              ? "bg-amber-500"
                              : "bg-muted-foreground/40"
                        )}
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <span className="truncate text-xs font-medium text-foreground">
                            {device.name}
                          </span>
                          {device.manual ? (
                            <Badge
                              variant="outline"
                              className="px-1 py-0 text-[9px]"
                            >
                              手动
                            </Badge>
                          ) : null}
                        </div>
                        <p className="truncate text-[11px] text-muted-foreground tabular-nums">
                          {device.ip}
                          {device.model_name ? ` · ${device.model_name}` : ""}
                        </p>
                      </div>
                      {isSelected ? (
                        <Check className="size-3.5 shrink-0 text-emerald-500" />
                      ) : null}
                    </button>

                    {device.manual ? (
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        className="size-7 shrink-0 text-muted-foreground hover:bg-destructive/15 hover:text-destructive"
                        disabled={isBusy}
                        onClick={() => void handleRemoveManual(device)}
                        aria-label={`移除 ${device.name}`}
                        title="移除手动设备"
                      >
                        <Trash2 className="size-3.5" />
                      </Button>
                    ) : null}
                  </div>
                );
              })}
            </div>
          )}

          <div className="space-y-2 border-t border-border pt-3">
            <label
              htmlFor="manualDeviceTarget"
              className="text-xs font-medium text-foreground"
            >
              手动配置设备 IP / 描述 XML
            </label>
            <div className="flex items-center gap-2">
              <Input
                id="manualDeviceTarget"
                type="text"
                value={manualTarget}
                onChange={(e) => setManualTarget(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") void handleAddManual();
                }}
                placeholder="例如 192.168.31.88 或 http://.../description.xml"
                className="h-8 text-xs"
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="h-8 shrink-0"
                disabled={addingManual}
                onClick={() => void handleAddManual()}
              >
                <Link2 className="size-3.5" />
                {addingManual ? "连接中..." : "连接"}
              </Button>
            </div>
          </div>

          <div className="space-y-2 border-t border-dashed border-border pt-3">
            <div className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
              <FlaskConical className="size-3.5" />
              <span>一键联调测试</span>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {TEST_CAST_MODES.map(({ mode, label }) => (
                <Button
                  key={mode}
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-8 text-xs"
                  disabled={!selectedDevice || testingMode !== null}
                  onClick={() => void handleCastTest(mode)}
                >
                  <Play className="size-3" />
                  {testingMode === mode ? "准备中..." : label}
                </Button>
              ))}
            </div>
          </div>
        </div>
      </SheetContent>
    </Sheet>
  );
}
