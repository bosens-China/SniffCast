import { useState } from "react";
import type { DlnaDevice, PlaybackStatus } from "@sniffcast/shared";
import {
  ChevronDown,
  ChevronUp,
  Link2,
  RefreshCw,
  Tv,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { cn } from "@/lib/utils";
import { remoteApi } from "../client";

interface TargetDeviceCardProps {
  devices: DlnaDevice[];
  selectedDevice: DlnaDevice | null;
  connected: boolean;
  onDevicesUpdated: (
    devices: DlnaDevice[],
    selected: DlnaDevice | null,
    connected: boolean
  ) => void;
  onStatusUpdated: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

function formatDeviceLabel(device: DlnaDevice): string {
  const star = device.preferred ? "★ " : "";
  const model = device.model_name ? ` (${device.model_name})` : "";
  return `${star}${device.name}${model} - ${device.ip}`;
}

export function TargetDeviceCard({
  devices,
  selectedDevice,
  connected,
  onDevicesUpdated,
  onStatusUpdated,
  onToast,
}: TargetDeviceCardProps) {
  const [scanning, setScanning] = useState(false);
  const [selecting, setSelecting] = useState(false);
  const [manualOpen, setManualOpen] = useState(false);
  const [manualTarget, setManualTarget] = useState("");
  const [connectingManual, setConnectingManual] = useState(false);

  const selectedValue = selectedDevice?.location || "";
  const hasSelectedInList = devices.some((d) => d.location === selectedValue);

  const handleScan = async () => {
    setScanning(true);
    try {
      const res = await remoteApi.scanDevices();
      onDevicesUpdated(res.devices, res.selected, res.connected);
      onToast(`发现 ${res.devices.length} 台 DLNA 设备`);
    } catch (err) {
      onToast(
        `扫描失败: ${err instanceof Error ? err.message : String(err)}`,
        true
      );
    } finally {
      setScanning(false);
    }
  };

  const handleSelect = async (target: string) => {
    if (!target || target === selectedValue) return;
    setSelecting(true);
    try {
      const res = await remoteApi.selectDevice(target);
      onStatusUpdated(res.status);
      onToast(`已切换到 ${res.selected.name}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setSelecting(false);
    }
  };

  const handleManualConnect = async () => {
    const target = manualTarget.trim();
    if (!target) {
      onToast("请先输入设备描述 XML 地址或电视 IP", true);
      return;
    }
    setConnectingManual(true);
    try {
      const res = await remoteApi.selectDevice(target);
      onStatusUpdated(res.status);
      const list = await remoteApi.listDevices();
      onDevicesUpdated(list.devices, list.selected, list.connected);
      setManualTarget("");
      onToast(`直连成功：${res.selected.name}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setConnectingManual(false);
    }
  };

  const badgeVariant = selectedDevice ? "secondary" : "outline";

  const badgeLabel =
    connected && selectedDevice
      ? `已连接 · ${selectedDevice.name}`
      : selectedDevice
        ? `离线 · ${selectedDevice.name}`
        : "未发现电视";

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
          <Tv className="size-4 text-primary" />
          <span>投屏目标电视 (DLNA)</span>
        </div>
        <Badge variant={badgeVariant}>
          <span
            className={cn(
              "size-1.5 rounded-full",
              connected && selectedDevice
                ? "bg-emerald-500"
                : selectedDevice
                  ? "bg-amber-500"
                  : "bg-muted-foreground"
            )}
          />
          <span className="max-w-[180px] truncate">{badgeLabel}</span>
        </Badge>
      </CardHeader>

      <CardContent className="flex flex-col gap-2.5">
        <div className="flex items-center gap-2">
          <div className="min-w-0 flex-1">
            {devices.length > 0 ? (
              <Select
                value={hasSelectedInList ? selectedValue : undefined}
                onValueChange={handleSelect}
                disabled={selecting || scanning}
              >
                <SelectTrigger aria-label="选择 DLNA 电视设备">
                  <SelectValue placeholder="请选择投屏电视设备" />
                </SelectTrigger>
                <SelectContent>
                  {devices.map((device) => (
                    <SelectItem key={device.location} value={device.location}>
                      {formatDeviceLabel(device)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : (
              <div className="flex h-8 items-center rounded-lg border border-dashed border-border bg-muted/40 px-2.5 text-xs text-muted-foreground">
                未发现 DLNA 电视（请确认电视已开机并连同一 Wi-Fi）
              </div>
            )}
          </div>

          <Button
            type="button"
            variant="secondary"
            onClick={handleScan}
            disabled={scanning}
          >
            <RefreshCw className={cn("size-3.5", scanning && "animate-spin")} />
            {scanning ? "扫描中..." : "扫描"}
          </Button>
        </div>

        <div>
          <button
            type="button"
            onClick={() => setManualOpen((prev) => !prev)}
            aria-expanded={manualOpen}
            className="inline-flex items-center gap-1 text-xs text-muted-foreground transition-colors hover:text-foreground cursor-pointer"
          >
            {manualOpen ? (
              <ChevronUp className="size-3.5" />
            ) : (
              <ChevronDown className="size-3.5" />
            )}
            <span>手动指定设备描述 URL / IP（SSDP 未搜到时兜底）</span>
          </button>

          {manualOpen && (
            <div className="mt-2 flex items-center gap-2">
              <Input
                type="text"
                value={manualTarget}
                onChange={(e) => setManualTarget(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    void handleManualConnect();
                  }
                }}
                placeholder="例如 http://192.168.31.xx:49152/description.xml 或电视 IP"
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleManualConnect}
                disabled={connectingManual}
              >
                <Link2 className="size-3.5" />
                {connectingManual ? "连接中..." : "直连"}
              </Button>
            </div>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
