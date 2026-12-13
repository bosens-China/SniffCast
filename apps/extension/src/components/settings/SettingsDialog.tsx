import { useEffect, useState } from "react";
import {
  Check,
  Cpu,
  FlaskConical,
  Loader2,
  Monitor,
  Moon,
  Sun,
  Wifi,
} from "lucide-react";
import {
  CAPABILITY_LABELS,
  DEFAULT_GATEWAY_URL,
  TEST_CAST_MODES,
  THEME_MODE_LABELS,
  type ThemeMode,
} from "@sniffcast/shared";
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
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";
import { useAppStore } from "@/store/useAppStore";
import { SettingsBackendSection } from "./SettingsBackendSection";
import { SettingsHistorySection } from "./SettingsHistorySection";

const COMPACT_CAPS = CAPABILITY_LABELS.filter((c) => c.shortLabel);

const THEME_OPTIONS: { value: ThemeMode; label: string; icon: typeof Sun }[] = [
  { value: "system", label: THEME_MODE_LABELS.system, icon: Monitor },
  { value: "light", label: THEME_MODE_LABELS.light, icon: Sun },
  { value: "dark", label: THEME_MODE_LABELS.dark, icon: Moon },
];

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
  const isAnyCasting = activeCastJob?.status === "casting";

  useEffect(() => {
    setUrlInput(gatewayUrl);
  }, [gatewayUrl, open]);

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>SniffCast 嗅投 · 设置与联调</DialogTitle>
          <DialogDescription>
            管理外观主题、本地网关、解码探测与最近播放历史
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-2.5">
          {/* Theme 3-way selector */}
          <div className="space-y-1">
            <label className="text-xs font-medium">界面主题</label>
            <div className="grid grid-cols-3 gap-1.5">
              {THEME_OPTIONS.map(({ value, label, icon: Icon }) => (
                <button
                  key={value}
                  type="button"
                  onClick={() => void setTheme(value)}
                  className={cn(
                    "flex h-7 items-center justify-center gap-1.5 rounded-lg border text-xs font-medium transition-colors cursor-pointer",
                    theme === value
                      ? "border-primary bg-primary text-primary-foreground shadow-xs"
                      : "border-border bg-background text-muted-foreground hover:bg-accent hover:text-foreground"
                  )}
                >
                  <Icon className="size-3.5" />
                  {label}
                </button>
              ))}
            </div>
          </div>

          {/* Gateway URL */}
          <div className="space-y-1">
            <div className="flex items-center justify-between">
              <label className="text-xs font-medium">本地网关地址</label>
              <Badge
                variant={gatewayOnline ? "success" : "destructive"}
                className="px-1.5 py-0 text-[10px]"
              >
                {gatewayOnline ? "在线" : "未连接"}
              </Badge>
            </div>
            <div className="flex items-center gap-1.5">
              <Input
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                placeholder={DEFAULT_GATEWAY_URL}
                className="h-7.5 text-xs"
              />
              <Button
                size="sm"
                variant="secondary"
                className="h-7.5 px-2.5"
                onClick={() => void setGatewayUrl(urlInput)}
              >
                <Check className="size-3.5" />
                应用
              </Button>
            </div>
          </div>

          {/* Mock Preview toggle */}
          <div className="flex items-center justify-between gap-2.5 rounded-xl border border-border bg-muted/40 px-2.5 py-2">
            <div className="flex items-center gap-2 min-w-0">
              <FlaskConical className="size-4 text-muted-foreground shrink-0" />
              <div className="min-w-0">
                <p className="text-xs font-medium">前端模拟预览模式 (Mock)</p>
                <p className="truncate text-[10px] text-muted-foreground">
                  无网关或投屏设备时也可完整预览所有界面
                </p>
              </div>
            </div>
            <Switch
              checked={mockMode}
              onCheckedChange={(v) => void setMockMode(v)}
            />
          </div>

          <SettingsHistorySection
            history={history}
            hasSelectedDevice={Boolean(selectedDevice)}
            busyAction={busyAction}
            activeCastJob={activeCastJob}
            isAnyCasting={isAnyCasting}
            onResume={(item) => void resumeHistory(item)}
            onDelete={(id) => void deleteHistory(id)}
          />

          {/* TV Capabilities & Test Cast */}
          <div className="space-y-1.5 rounded-xl border border-border p-2.5">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-xs font-medium">
                <Cpu className="size-3.5 text-muted-foreground" />
                设备解码能力 &amp; 字幕实测
              </span>
              <Button
                size="sm"
                variant="outline"
                className="h-6.5 px-2 text-[11px]"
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
                {COMPACT_CAPS.map(({ key, shortLabel }) => (
                  <Badge
                    key={key}
                    variant={capabilities.summary[key] ? "secondary" : "outline"}
                    className="px-1.5 py-0 text-[10px]"
                  >
                    {capabilities.summary[key] ? "✓ " : "— "}
                    {shortLabel}
                  </Badge>
                ))}
              </div>
            )}

            <div className="flex flex-wrap gap-1.5 pt-0.5">
              {TEST_CAST_MODES.map(({ mode, shortLabel }) => (
                <Button
                  key={mode}
                  size="sm"
                  variant="secondary"
                  className="h-6.5 px-2 text-[11px]"
                  disabled={!selectedDevice || isAnyCasting}
                  onClick={() => void castTest(mode)}
                >
                  {shortLabel}
                </Button>
              ))}
            </div>
          </div>

          {gatewayOnline && !mockMode && gatewayConfig && (
            <SettingsBackendSection
              gatewayConfig={gatewayConfig}
              onSave={(patch) => void saveGatewayConfig(patch)}
            />
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
