import { useEffect, useState } from "react";
import {
  Check,
  ChevronDown,
  ChevronUp,
  Cpu,
  FlaskConical,
  History,
  Loader2,
  Monitor,
  Moon,
  RotateCcw,
  Sun,
  Trash2,
  Wifi,
} from "lucide-react";
import { formatDuration, type ThemeMode } from "@sniffcast/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { useAppStore } from "@/store/useAppStore";

const CAP_LABELS: Record<string, string> = {
  mp4: "MP4",
  mkv: "MKV",
  hls_m3u8: "HLS m3u8",
  mpeg_ts: "MPEG-TS",
  hevc_h265: "H.265",
  vp9: "VP9",
  av1: "AV1",
  subtitle_srt: "SRT 字幕",
};

export function SettingsDialog() {
  const open = useAppStore((s) => s.settingsOpen);
  const setOpen = useAppStore((s) => s.setSettingsOpen);
  const theme = useAppStore((s) => s.theme);
  const setTheme = useAppStore((s) => s.setTheme);
  const gatewayUrl = useAppStore((s) => s.gatewayUrl);
  const setGatewayUrl = useAppStore((s) => s.setGatewayUrl);
  const mockMode = useAppStore((s) => s.mockMode);
  const setMockMode = useAppStore((s) => s.setMockMode);
  const gatewayOnline = useAppStore((s) => s.gatewayOnline);
  const selectedDevice = useAppStore((s) => s.selectedDevice);
  const busyAction = useAppStore((s) => s.busyAction);
  const activeCastJob = useAppStore((s) => s.activeCastJob);
  const capabilities = useAppStore((s) => s.capabilities);
  const loadingCaps = useAppStore((s) => s.loadingCaps);
  const loadCapabilities = useAppStore((s) => s.loadCapabilities);
  const gatewayConfig = useAppStore((s) => s.gatewayConfig);
  const saveGatewayConfig = useAppStore((s) => s.saveGatewayConfig);
  const castTest = useAppStore((s) => s.castTest);
  const history = useAppStore((s) => s.history);
  const resumeHistory = useAppStore((s) => s.resumeHistory);
  const deleteHistory = useAppStore((s) => s.deleteHistory);

  const [urlInput, setUrlInput] = useState(gatewayUrl);
  const [lanIp, setLanIp] = useState("");
  const [cacheMb, setCacheMb] = useState("1024");
  const [historyOpen, setHistoryOpen] = useState(false);

  const isAnyCasting = activeCastJob?.status === "casting";

  useEffect(() => {
    setUrlInput(gatewayUrl);
  }, [gatewayUrl, open]);

  useEffect(() => {
    if (gatewayConfig) {
      setLanIp(gatewayConfig.config.lan_ip || "");
      setCacheMb(String(gatewayConfig.config.torrserver_cache_mb || 1024));
    }
  }, [gatewayConfig]);

  const themeOptions: { value: ThemeMode; label: string; icon: typeof Sun }[] =
    [
      { value: "system", label: "跟随系统", icon: Monitor },
      { value: "light", label: "浅色", icon: Sun },
      { value: "dark", label: "深色", icon: Moon },
    ];

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>SniffCast 设置与联调工具</DialogTitle>
          <DialogDescription>
            管理外观主题、本地网关、解码探测与最近播放历史
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-3.5">
          {/* Theme 3-way selector */}
          <div className="space-y-1.5">
            <label className="text-xs font-medium">界面主题</label>
            <div className="grid grid-cols-3 gap-1.5">
              {themeOptions.map(({ value, label, icon: Icon }) => (
                <button
                  key={value}
                  type="button"
                  onClick={() => void setTheme(value)}
                  className={`flex items-center justify-center gap-1.5 rounded-lg border py-1.5 text-xs font-medium transition-colors cursor-pointer ${
                    theme === value
                      ? "border-primary bg-primary/12 text-primary"
                      : "border-border bg-background hover:bg-accent"
                  }`}
                >
                  <Icon className="size-3.5" />
                  {label}
                </button>
              ))}
            </div>
          </div>

          {/* Gateway URL */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <label className="text-xs font-medium">本地网关地址</label>
              <Badge variant={gatewayOnline ? "success" : "destructive"}>
                {gatewayOnline ? "在线" : "未连接"}
              </Badge>
            </div>
            <div className="flex items-center gap-1.5">
              <Input
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                placeholder="http://127.0.0.1:8000"
              />
              <Button
                variant="secondary"
                onClick={() => void setGatewayUrl(urlInput)}
              >
                <Check className="size-3.5" />
                应用
              </Button>
            </div>
          </div>

          {/* Mock Preview toggle */}
          <div className="flex items-center justify-between gap-3 rounded-xl border border-border bg-muted/40 px-3 py-2.5">
            <div className="flex items-center gap-2">
              <FlaskConical className="size-4 text-amber-500 shrink-0" />
              <div>
                <p className="text-xs font-medium">前端模拟预览模式 (Mock)</p>
                <p className="text-[10px] text-muted-foreground">
                  无电视/网关时也可完整预览嗅探、YouTube 与磁力界面
                </p>
              </div>
            </div>
            <Switch
              checked={mockMode}
              onCheckedChange={(v) => void setMockMode(v)}
            />
          </div>

          {/* Collapsible Playback History */}
          <div className="rounded-xl border border-border overflow-hidden">
            <button
              type="button"
              onClick={() => setHistoryOpen((v) => !v)}
              className="flex w-full items-center justify-between gap-2 px-3 py-2.5 text-left hover:bg-muted/40 transition-colors cursor-pointer"
            >
              <span className="flex items-center gap-1.5 text-xs font-medium">
                <History className="size-3.5 text-primary" />
                最近播放历史（断点续播）
              </span>
              <div className="flex items-center gap-1.5 shrink-0">
                <Badge variant="outline" className="text-[10px]">
                  {history.length} 条
                </Badge>
                {historyOpen ? (
                  <ChevronUp className="size-3.5 text-muted-foreground" />
                ) : (
                  <ChevronDown className="size-3.5 text-muted-foreground" />
                )}
              </div>
            </button>

            {historyOpen && (
              <div className="border-t border-border/70 px-3 py-2.5 space-y-1.5">
                {history.length === 0 ? (
                  <div className="rounded-lg border border-dashed border-border py-4 text-center text-[11px] text-muted-foreground">
                    暂无播放历史
                  </div>
                ) : (
                  <div className="max-h-[190px] overflow-y-auto space-y-1.5 pr-0.5">
                    {history.slice(0, 10).map((item) => {
                      const isResuming =
                        busyAction === item.id ||
                        (isAnyCasting && activeCastJob?.targetKey === item.id);
                      return (
                        <div
                          key={item.id}
                          className="flex items-center justify-between gap-2 rounded-lg border border-border/80 bg-muted/30 px-2.5 py-1.5"
                        >
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-[11px] font-medium">
                              {item.title}
                            </p>
                            <p className="text-[10px] text-muted-foreground tabular-nums truncate">
                              上次看到 {formatDuration(item.position)}
                              {item.duration > 0
                                ? ` / ${formatDuration(item.duration)}`
                                : ""}
                              {" · "}
                              {item.source_type}
                            </p>
                          </div>
                          <div className="flex items-center gap-1 shrink-0">
                            <Button
                              size="sm"
                              variant="secondary"
                              className="h-6 px-2 text-[11px]"
                              disabled={
                                !selectedDevice || isResuming || isAnyCasting
                              }
                              onClick={() => void resumeHistory(item)}
                            >
                              {isResuming ? (
                                <Loader2 className="size-3 animate-spin" />
                              ) : (
                                <RotateCcw className="size-3" />
                              )}
                              续播
                            </Button>
                            <Button
                              size="icon-sm"
                              variant="ghost"
                              className="size-6"
                              onClick={() => void deleteHistory(item.id)}
                              title="删除记录"
                            >
                              <Trash2 className="size-3 text-muted-foreground hover:text-destructive" />
                            </Button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* TV Capabilities & Test Cast */}
          <div className="space-y-2 rounded-xl border border-border p-3">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-xs font-medium">
                <Cpu className="size-3.5 text-primary" />
                电视解码能力 &amp; 字幕实测
              </span>
              <Button
                size="sm"
                variant="outline"
                disabled={!selectedDevice || loadingCaps}
                onClick={() => void loadCapabilities(true)}
              >
                {loadingCaps ? (
                  <Loader2 className="size-3 animate-spin" />
                ) : (
                  <Wifi className="size-3" />
                )}
                读取协议
              </Button>
            </div>

            {capabilities && (
              <div className="flex flex-wrap gap-1">
                {Object.entries(CAP_LABELS).map(([k, label]) => (
                  <Badge
                    key={k}
                    variant={capabilities.summary[k] ? "success" : "outline"}
                  >
                    {capabilities.summary[k] ? "✓ " : "— "}
                    {label}
                  </Badge>
                ))}
              </div>
            )}

            <div className="flex flex-wrap gap-1.5 pt-1">
              <Button
                size="sm"
                variant="secondary"
                disabled={!selectedDevice || isAnyCasting}
                onClick={() => void castTest("mp4")}
              >
                测 MP4
              </Button>
              <Button
                size="sm"
                variant="secondary"
                disabled={!selectedDevice || isAnyCasting}
                onClick={() => void castTest("mkv_softsub")}
              >
                测 MKV 内嵌字幕
              </Button>
              <Button
                size="sm"
                variant="secondary"
                disabled={!selectedDevice || isAnyCasting}
                onClick={() => void castTest("mp4_ext_srt")}
              >
                测 MP4+外挂SRT
              </Button>
            </div>
          </div>

          {/* Backend Gateway Config */}
          {gatewayOnline && !mockMode && gatewayConfig && (
            <div className="space-y-2 rounded-xl border border-border p-3">
              <p className="text-xs font-medium">后端网关参数</p>
              <div className="space-y-1.5">
                <label className="text-[11px] text-muted-foreground">
                  物理局域网网卡 IP（当前：{gatewayConfig.resolved_lan_ip}）
                </label>
                <Select
                  value={lanIp || "__auto__"}
                  onValueChange={(v) => setLanIp(v === "__auto__" ? "" : v)}
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="__auto__">
                      自动探测 ({gatewayConfig.resolved_lan_ip})
                    </SelectItem>
                    {gatewayConfig.network_candidates.map((c) => (
                      <SelectItem key={c.ip} value={c.ip}>
                        {c.ip} ({c.interface}
                        {c.virtual ? " · 虚拟" : ""})
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              <div className="space-y-1">
                <label className="text-[11px] text-muted-foreground">
                  磁力内存缓存 (MB)
                </label>
                <Input
                  type="number"
                  value={cacheMb}
                  onChange={(e) => setCacheMb(e.target.value)}
                />
              </div>

              <Button
                size="sm"
                className="w-full"
                onClick={() =>
                  void saveGatewayConfig({
                    lan_ip: lanIp,
                    torrserver_cache_mb: Number(cacheMb) || 1024,
                  })
                }
              >
                保存后端配置
              </Button>
            </div>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
