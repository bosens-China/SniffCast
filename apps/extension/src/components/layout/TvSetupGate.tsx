import { useState, type FormEvent } from "react";
import {
  CheckCircle2,
  Loader2,
  Plus,
  Radar,
  RefreshCw,
  ServerCrash,
  Trash2,
  Tv,
  Wifi,
  X,
} from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent, CardHeader } from "@sniffcast/ui/card";
import { Input } from "@sniffcast/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@sniffcast/ui/select";
import { resolveDeviceKey } from "@/lib/remoteSessions";
import { cn } from "@sniffcast/ui/utils";
import { useAppStore } from "@/store/useAppStore";

interface TvSetupGateProps {
  expanded: boolean;
  onClose?: () => void;
}

export function TvSetupGate({ expanded, onClose }: TvSetupGateProps) {
  const checkingGateway = useAppStore((s) => s.checkingGateway);
  const gatewayOnline = useAppStore((s) => s.gatewayOnline);
  const gatewayUrl = useAppStore((s) => s.gatewayUrl);
  const devices = useAppStore((s) => s.devices);
  const selectedDevice = useAppStore((s) => s.selectedDevice);
  const tabSnapshot = useAppStore((s) => s.tabSnapshot);
  const tabCastSessions = useAppStore((s) => s.tabCastSessions);
  const scanning = useAppStore((s) => s.scanning);
  const pendingCast = useAppStore((s) => s.pendingCast);
  const cancelPendingCast = useAppStore((s) => s.cancelPendingCast);
  const busyAction = useAppStore((s) => s.busyAction);
  const scanDevices = useAppStore((s) => s.scanDevices);
  const selectDevice = useAppStore((s) => s.selectDevice);
  const addDevice = useAppStore((s) => s.addDevice);
  const removeDevice = useAppStore((s) => s.removeDevice);
  const refreshAll = useAppStore((s) => s.refreshAll);
  const castTest = useAppStore((s) => s.castTest);

  const [manualTarget, setManualTarget] = useState("");
  const [showAddForm, setShowAddForm] = useState(false);

  const needsSetup = !checkingGateway && (!gatewayOnline || !selectedDevice);
  const showConnecting = checkingGateway && !selectedDevice && !gatewayOnline;
  if (!needsSetup && !showConnecting && !expanded) {
    return null;
  }

  if (showConnecting && !expanded) {
    return (
      <Card className="border-border bg-muted/40">
        <CardContent className="flex items-center justify-center gap-2 p-2.5 text-xs text-muted-foreground">
          <Loader2 className="size-3.5 animate-spin text-primary" />
          <span>正在连接本地网关与局域网投屏设备...</span>
        </CardContent>
      </Card>
    );
  }

  const manualDevices = devices.filter((d) => d.manual);
  const isSingleLocked = devices.length === 1 && Boolean(selectedDevice);
  const currentTabId = tabSnapshot?.tabId;
  const sessionByDeviceKey = new Map(
    tabCastSessions.map((s) => [s.deviceKey, s])
  );
  const selectedKey = selectedDevice ? resolveDeviceKey(selectedDevice) : "";
  const selectedSession = selectedKey
    ? sessionByDeviceKey.get(selectedKey)
    : undefined;
  const selectedOccupiedByOtherTab = Boolean(
    selectedSession &&
      typeof currentTabId === "number" &&
      selectedSession.tabId !== currentTabId
  );

  async function handleAddDevice(e?: FormEvent) {
    e?.preventDefault();
    const target = manualTarget.trim();
    if (!target) return;
    const ok = await addDevice(target);
    if (ok) {
      setManualTarget("");
      setShowAddForm(false);
    }
  }

  return (
    <Card className="border-border bg-card">
      <CardHeader className="px-3 pt-2.5 pb-1.5">
        <div className="flex items-center gap-2 min-w-0">
          <div className="flex size-6 shrink-0 items-center justify-center rounded-md border border-border bg-secondary text-foreground">
            <Tv className="size-3.5" />
          </div>
          <div className="min-w-0">
            <div className="text-xs font-semibold truncate">
              {needsSetup
                ? "前置配置 · 连接电视"
                : devices.length > 1
                  ? `投屏目标设备 (${devices.length} 台)`
                  : "已锁定投屏设备"}
            </div>
            <div className="text-[10px] text-muted-foreground truncate">
              {!gatewayOnline
                ? `未检测到本地网关 (${gatewayUrl})`
                : isSingleLocked
                  ? "单设备已自动锁定，可随时扫描或手动添加更多设备"
                  : devices.length > 1
                    ? "支持多设备快速切换或手动添加局域网 DLNA 设备"
                    : scanning
                      ? "正在自动扫描局域网投屏设备..."
                      : "本地网关在线，扫描局域网智能电视或输入 IP 添加"}
            </div>
          </div>
        </div>
        {!needsSetup && onClose && (
          <Button
            variant="ghost"
            size="sm"
            className="h-6 px-2 text-[11px]"
            onClick={onClose}
          >
            收起
          </Button>
        )}
      </CardHeader>

      <CardContent className="px-3 pb-2.5 space-y-2">
        {!gatewayOnline ? (
          <div className="space-y-2 rounded-lg border border-destructive/25 bg-destructive/5 p-2">
            <div className="flex items-start gap-2 text-xs">
              <ServerCrash className="mt-0.5 size-4 shrink-0 text-destructive" />
              <div className="space-y-0.5">
                <p className="font-medium text-foreground">无法连接网关</p>
                <p className="text-[11px] text-muted-foreground leading-snug">
                  请检查网关地址。如果网关尚未启动，在项目根目录运行{" "}
                  <code className="rounded bg-muted px-1 py-0.5 text-[10px]">
                    pnpm run start:gateway
                  </code>
                  。
                </p>
              </div>
            </div>
            <Button
              size="sm"
              className="h-7 w-full"
              onClick={() => void refreshAll()}
            >
              <RefreshCw className="size-3" />
              重新检测网关
            </Button>
          </div>
        ) : (
          <>
            {pendingCast && (
              <div className="flex items-center justify-between gap-2 rounded-lg border border-border bg-muted/60 px-2 py-1 text-[11px]">
                <div className="flex items-center gap-1.5 min-w-0">
                  {pendingCast.phase === "scanning" ? (
                    <Loader2 className="size-3 shrink-0 animate-spin text-foreground" />
                  ) : (
                    <Tv className="size-3 shrink-0 text-muted-foreground" />
                  )}
                  <span className="truncate text-foreground">
                    {pendingCast.phase === "scanning"
                      ? `搜索设备中，找到后自动投屏：${pendingCast.label}`
                      : `选择或添加设备后自动投屏：${pendingCast.label}`}
                  </span>
                </div>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="h-5 px-1.5 text-[10px] shrink-0 text-muted-foreground hover:text-foreground"
                  onClick={cancelPendingCast}
                >
                  <X className="size-2.5" />
                  取消
                </Button>
              </div>
            )}

            <div className="flex items-center gap-1.5">
              <div className="flex-1 min-w-0">
                <Select
                  value={selectedDevice?.location || ""}
                  onValueChange={(val) => void selectDevice(val)}
                >
                  <SelectTrigger className="h-7.5 text-xs">
                    <SelectValue
                      placeholder={
                        devices.length > 0
                          ? "请选择局域网智能电视"
                          : "暂未发现设备，请点右侧扫描"
                      }
                    />
                  </SelectTrigger>
                  <SelectContent>
                    {devices.map((d) => {
                      const dSession = sessionByDeviceKey.get(
                        resolveDeviceKey(d)
                      );
                      const statusTag = dSession
                        ? dSession.tabId === currentTabId
                          ? " · 本页投屏中"
                          : " · 其他页投屏中"
                        : "";
                      return (
                        <SelectItem key={d.location} value={d.location}>
                          {d.preferred ? "★ " : ""}
                          {d.name} ({d.ip})
                          {d.manual ? " · 手动" : ""}
                          {statusTag}
                        </SelectItem>
                      );
                    })}
                  </SelectContent>
                </Select>
              </div>

              <Button
                size="sm"
                className="h-7.5 px-2.5"
                variant={selectedDevice ? "outline" : "default"}
                disabled={scanning}
                onClick={() => void scanDevices()}
              >
                {scanning ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Radar className="size-3.5" />
                )}
                {scanning ? "扫描中" : "扫描"}
              </Button>
            </div>

            {selectedDevice && (
              <div className="space-y-1">
                <div className="flex items-center justify-between gap-2 rounded-lg bg-muted/60 px-2.5 py-1 text-[11px]">
                  <div className="flex items-center gap-1.5 min-w-0">
                    <CheckCircle2 className="size-3.5 shrink-0 text-emerald-500" />
                    <span className="truncate font-medium">
                      {selectedDevice.name}
                    </span>
                    <Badge variant="outline" className="px-1.5 py-0 text-[10px] shrink-0">
                      {selectedDevice.ip}
                    </Badge>
                    {selectedDevice.manual && (
                      <Badge variant="secondary" className="px-1.5 py-0 text-[9px] shrink-0">
                        手动
                      </Badge>
                    )}
                  </div>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="h-6 px-2 text-[11px] shrink-0"
                    disabled={busyAction !== null}
                    onClick={() => void castTest("mp4")}
                  >
                    <Wifi className="size-3" />
                    测试
                  </Button>
                </div>
                {selectedOccupiedByOtherTab && (
                  <p className="rounded-lg border border-border bg-muted/55 px-2 py-1 text-[10px] leading-snug text-muted-foreground">
                    {devices.length > 1
                      ? "该设备正由其他标签页投屏；可切换其他空闲设备，或在此页投屏接管。"
                      : "该设备正由其他标签页投屏；在此标签页投屏将自动接管控制权。"}
                  </p>
                )}
              </div>
            )}

            {manualDevices.length > 0 && (
              <div className="space-y-1 rounded-lg border border-border/70 bg-muted/30 p-1.5">
                <div className="px-0.5 text-[10px] font-medium text-muted-foreground">
                  已保存的手动设备 ({manualDevices.length})
                </div>
                <div className="max-h-24 overflow-y-auto space-y-1">
                  {manualDevices.map((d) => {
                    const isCurrent = selectedDevice?.location === d.location;
                    return (
                      <div
                        key={d.location}
                        className="flex items-center justify-between gap-1.5 rounded-md bg-background/80 px-2 py-0.5 text-[11px]"
                      >
                        <button
                          type="button"
                          onClick={() => void selectDevice(d.location)}
                          className="flex items-center gap-1.5 min-w-0 flex-1 text-left cursor-pointer hover:text-primary transition-colors"
                          title={`切换至 ${d.name} (${d.location})`}
                        >
                          <span
                            className={cn(
                              "size-1.5 rounded-full shrink-0",
                              isCurrent ? "bg-emerald-500" : "bg-muted-foreground/40"
                            )}
                          />
                          <span className="truncate font-medium">{d.name}</span>
                          <span className="text-[10px] text-muted-foreground shrink-0">
                            {d.ip}
                          </span>
                        </button>
                        <Button
                          size="icon-sm"
                          variant="ghost"
                          className="size-5 shrink-0 text-muted-foreground hover:text-destructive"
                          disabled={busyAction === "remove_device"}
                          onClick={() => void removeDevice(d.location)}
                          title="移除此手动设备"
                        >
                          <Trash2 className="size-3" />
                        </Button>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            <button
              type="button"
              onClick={() => setShowAddForm((v) => !v)}
              className="flex items-center gap-1 text-[11px] font-medium text-primary hover:underline underline-offset-2 cursor-pointer"
            >
              <Plus className="size-3" />
              {showAddForm ? "收起添加设备" : "添加设备"}
            </button>

            {showAddForm && (
              <form onSubmit={(e) => void handleAddDevice(e)} className="space-y-1">
                <div className="flex items-center gap-1.5">
                  <Input
                    value={manualTarget}
                    onChange={(e) => setManualTarget(e.target.value)}
                    placeholder="输入局域网 IP 或 http://.../description.xml"
                    className="h-7.5 text-xs"
                  />
                  <Button
                    type="submit"
                    size="sm"
                    variant="secondary"
                    className="h-7.5 px-2.5"
                    disabled={
                      !manualTarget.trim() || busyAction === "add_device"
                    }
                  >
                    {busyAction === "add_device" ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <Plus className="size-3.5" />
                    )}
                    添加
                  </Button>
                </div>
                <p className="text-[10px] text-muted-foreground">
                  支持输入投屏设备 IP（自动探测 DLNA 端口）或完整 UPnP XML 地址
                </p>
              </form>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
