import { useState, type FormEvent } from "react";
import {
  CheckCircle2,
  FlaskConical,
  Loader2,
  Plus,
  Radar,
  RefreshCw,
  ServerCrash,
  Trash2,
  Tv,
  Wifi,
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
import { resolveDeviceKey } from "@/lib/remoteSessions";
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
  const busyAction = useAppStore((s) => s.busyAction);
  const mockMode = useAppStore((s) => s.mockMode);
  const scanDevices = useAppStore((s) => s.scanDevices);
  const selectDevice = useAppStore((s) => s.selectDevice);
  const addDevice = useAppStore((s) => s.addDevice);
  const removeDevice = useAppStore((s) => s.removeDevice);
  const refreshAll = useAppStore((s) => s.refreshAll);
  const setMockMode = useAppStore((s) => s.setMockMode);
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
        <CardContent className="flex items-center justify-center gap-2 py-3 text-xs text-muted-foreground">
          <Loader2 className="size-3.5 animate-spin text-primary" />
          <span>正在连接本地网关与局域网电视...</span>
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
    <Card
      className={
        needsSetup
          ? "border-primary/40 bg-gradient-to-b from-primary/[0.06] to-card"
          : "border-border"
      }
    >
      <CardHeader className="pb-2">
        <div className="flex items-center gap-2 min-w-0">
          <div className="flex size-6 shrink-0 items-center justify-center rounded-md bg-primary/15 text-primary">
            <Tv className="size-3.5" />
          </div>
          <div className="min-w-0">
            <div className="text-xs font-semibold truncate">
              {needsSetup
                ? "前置配置 · 连接电视"
                : devices.length > 1
                  ? `投屏目标电视 (${devices.length} 台)`
                  : "已锁定投屏电视"}
            </div>
            <div className="text-[10px] text-muted-foreground truncate">
              {!gatewayOnline
                ? `未检测到本地网关 (${gatewayUrl})`
                : isSingleLocked
                  ? "单设备已自动锁定，可随时扫描或手动添加更多设备"
                  : devices.length > 1
                    ? "支持多设备快速切换或手动添加局域网 DLNA 电视"
                    : "本地网关在线，扫描局域网电视或手动输入 IP 添加"}
            </div>
          </div>
        </div>
        {!needsSetup && onClose && (
          <Button variant="ghost" size="sm" onClick={onClose}>
            收起
          </Button>
        )}
      </CardHeader>

      <CardContent className="space-y-2.5">
        {!gatewayOnline ? (
          <div className="space-y-2 rounded-lg border border-destructive/25 bg-destructive/5 p-2.5">
            <div className="flex items-start gap-2 text-xs">
              <ServerCrash className="mt-0.5 size-4 shrink-0 text-destructive" />
              <div className="space-y-1">
                <p className="font-medium text-foreground">本地网关未启动</p>
                <p className="text-[11px] text-muted-foreground leading-relaxed">
                  请先在项目目录运行{" "}
                  <code className="rounded bg-muted px-1 py-0.5 text-[10px]">
                    pnpm start:gateway
                  </code>{" "}
                  或{" "}
                  <code className="rounded bg-muted px-1 py-0.5 text-[10px]">
                    pnpm dev
                  </code>{" "}
                  启动局域网推流引擎。
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2 pt-0.5">
              <Button
                size="sm"
                variant="outline"
                className="flex-1"
                onClick={() => void refreshAll()}
              >
                <RefreshCw className="size-3" />
                重新检测网关
              </Button>
              <Button
                size="sm"
                className="flex-1"
                onClick={() => void setMockMode(true)}
              >
                <FlaskConical className="size-3" />
                模拟数据预览
              </Button>
            </div>
          </div>
        ) : (
          <>
            <div className="flex items-center gap-1.5">
              <div className="flex-1 min-w-0">
                <Select
                  value={selectedDevice?.location || ""}
                  onValueChange={(val) => void selectDevice(val)}
                >
                  <SelectTrigger>
                    <SelectValue
                      placeholder={
                        devices.length > 0
                          ? "请选择局域网电视"
                          : "暂未发现电视，请点右侧扫描"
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
                size="default"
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
              <div className="space-y-1.5">
                <div className="flex items-center justify-between gap-2 rounded-lg bg-muted/60 px-2.5 py-1.5 text-[11px]">
                  <div className="flex items-center gap-1.5 min-w-0">
                    <CheckCircle2 className="size-3.5 shrink-0 text-emerald-500" />
                    <span className="truncate font-medium">
                      {selectedDevice.name}
                    </span>
                    <Badge variant="outline" className="text-[10px] shrink-0">
                      {selectedDevice.ip}
                    </Badge>
                    {selectedDevice.manual && (
                      <Badge variant="secondary" className="text-[9px] shrink-0">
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
                  <p className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[10px] leading-relaxed text-amber-700 dark:text-amber-300">
                    {devices.length > 1
                      ? "该设备正由其他标签页投屏；可切换其他空闲设备并发投屏，或直接在此页投屏接管该设备。"
                      : "该设备正由其他标签页投屏；在此标签页投屏将自动使原标签页的投屏控制失效。"}
                  </p>
                )}
              </div>
            )}

            {manualDevices.length > 0 && (
              <div className="space-y-1 rounded-lg border border-border/70 bg-muted/30 p-2">
                <div className="text-[10px] font-medium text-muted-foreground">
                  已保存的手动设备 ({manualDevices.length})
                </div>
                <div className="space-y-1">
                  {manualDevices.map((d) => {
                    const isCurrent = selectedDevice?.location === d.location;
                    return (
                      <div
                        key={d.location}
                        className="flex items-center justify-between gap-1.5 rounded-md bg-background/80 px-2 py-1 text-[11px]"
                      >
                        <button
                          type="button"
                          onClick={() => void selectDevice(d.location)}
                          className="flex items-center gap-1.5 min-w-0 flex-1 text-left cursor-pointer hover:text-primary transition-colors"
                          title={`切换至 ${d.name} (${d.location})`}
                        >
                          <span
                            className={`size-1.5 rounded-full shrink-0 ${
                              isCurrent ? "bg-emerald-500" : "bg-muted-foreground/40"
                            }`}
                          />
                          <span className="truncate font-medium">{d.name}</span>
                          <span className="text-[10px] text-muted-foreground shrink-0">
                            {d.ip}
                          </span>
                        </button>
                        <Button
                          size="icon-sm"
                          variant="ghost"
                          className="size-6 shrink-0 text-muted-foreground hover:text-destructive"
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

            <div className="flex items-center justify-between text-[11px]">
              <button
                type="button"
                onClick={() => setShowAddForm((v) => !v)}
                className="inline-flex items-center gap-1 font-medium text-primary hover:underline underline-offset-2 cursor-pointer"
              >
                <Plus className="size-3" />
                {showAddForm ? "收起添加设备" : "添加设备"}
              </button>
              {mockMode && (
                <button
                  type="button"
                  onClick={() => void setMockMode(false)}
                  className="text-amber-600 dark:text-amber-400 hover:underline cursor-pointer"
                >
                  退出模拟预览
                </button>
              )}
            </div>

            {showAddForm && (
              <form onSubmit={(e) => void handleAddDevice(e)} className="space-y-1.5">
                <div className="flex items-center gap-1.5">
                  <Input
                    value={manualTarget}
                    onChange={(e) => setManualTarget(e.target.value)}
                    placeholder="192.168.31.207 或 http://.../description.xml"
                  />
                  <Button
                    type="submit"
                    size="default"
                    variant="secondary"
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
                  支持输入电视局域网 IP（自动探测常用 DLNA 端口）或完整 UPnP 描述 XML 地址
                </p>
              </form>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
