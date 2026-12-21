import { useCallback, useEffect, useState } from "react";
import {
  DEFAULT_TORRSERVER_CACHE_MB,
  type BrowserAuthStatus,
  type NetworkCandidate,
} from "@sniffcast/shared";
import {
  CheckCircle2,
  ChevronDown,
  KeyRound,
  Loader2,
  Save,
  Settings2,
  Trash2,
} from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { Input } from "@sniffcast/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@sniffcast/ui/select";
import { cn } from "@sniffcast/ui/utils";
import { SiteProbeHint } from "@/modules/connectivity/SourceConnectivityBanner";
import type { SourceConnectivityState } from "@/modules/connectivity/useSourceConnectivity";
import { remoteApi } from "@/modules/hooks/client";
import { ResponsiveModal } from "@/modules/viewport/ResponsiveModal";
import { useViewport } from "@/modules/viewport/useViewport";

interface GatewaySettingsDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  authStatus: BrowserAuthStatus | null;
  authBusy: boolean;
  onRefreshAuth: () => Promise<void>;
  onOpenAuthWindow: () => Promise<void>;
  onCompleteAuth: () => Promise<void>;
  onClearAuth: () => Promise<void>;
  onSaved: () => void;
  connectivity?: SourceConnectivityState;
  onToast: (message: string, isError?: boolean) => void;
}

const AUTO_LAN_VALUE = "__auto__";

export function GatewaySettingsDialog({
  open,
  onOpenChange,
  authStatus,
  authBusy,
  onRefreshAuth,
  onOpenAuthWindow,
  onCompleteAuth,
  onClearAuth,
  onSaved,
  connectivity,
  onToast,
}: GatewaySettingsDialogProps) {
  const { isDesktop } = useViewport();
  const isTouch = !isDesktop;
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [resolvedLanIp, setResolvedLanIp] = useState("");
  const [candidates, setCandidates] = useState<NetworkCandidate[]>([]);
  const [lanSelection, setLanSelection] = useState(AUTO_LAN_VALUE);
  const [cacheMb, setCacheMb] = useState(String(DEFAULT_TORRSERVER_CACHE_MB));
  const [catalog4kvmUrl, setCatalog4kvmUrl] = useState("https://www.4kvm.net");
  const [catalogCilixiongUrl, setCatalogCilixiongUrl] = useState("https://www.cilixiong.org");

  const loadConfig = useCallback(async () => {
    setLoading(true);
    try {
      const res = await remoteApi.getConfig();
      setResolvedLanIp(res.resolved_lan_ip || "");
      setCandidates(res.network_candidates ?? []);
      const currentIp = res.config.lan_ip?.trim() || "";
      setLanSelection(currentIp || AUTO_LAN_VALUE);
      setCacheMb(String(res.config.torrserver_cache_mb || DEFAULT_TORRSERVER_CACHE_MB));
      setCatalog4kvmUrl(res.config.catalog_4kvm_url?.trim() || "https://www.4kvm.net");
      setCatalogCilixiongUrl(res.config.catalog_cilixiong_url?.trim() || "https://www.cilixiong.org");
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setLoading(false);
    }
  }, [onToast]);

  useEffect(() => {
    if (open) {
      setShowAdvanced(false);
      void loadConfig();
      void onRefreshAuth();
    }
  }, [open, loadConfig, onRefreshAuth]);

  const handleSave = async () => {
    const parsedCache = Number(cacheMb);
    const safeCache =
      Number.isFinite(parsedCache) && parsedCache >= 64
        ? Math.min(8192, Math.round(parsedCache))
        : DEFAULT_TORRSERVER_CACHE_MB;
    setSaving(true);
    try {
      await remoteApi.updateConfig({
        lan_ip: lanSelection === AUTO_LAN_VALUE ? "" : lanSelection,
        torrserver_cache_mb: safeCache,
        catalog_4kvm_url: catalog4kvmUrl.trim() || "https://www.4kvm.net",
        catalog_cilixiong_url: catalogCilixiongUrl.trim() || "https://www.cilixiong.org",
      });
      onOpenChange(false);
      onToast("设置已保存");
      onSaved();
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setSaving(false);
    }
  };

  const hasCustomSavedIp =
    lanSelection !== AUTO_LAN_VALUE && !candidates.some((c) => c.ip === lanSelection);
  const hasStoredAuth = Boolean(authStatus?.has_profile || authStatus?.has_cookies_txt);

  const authBadge = authStatus?.window_open ? (
    <Badge variant="secondary" className="gap-1 px-1.5 py-0 text-[10px]">
      <span className="size-1.5 animate-pulse rounded-full bg-amber-500" />
      登录窗口已打开
    </Badge>
  ) : hasStoredAuth ? (
    <Badge variant="secondary" className="gap-1 px-1.5 py-0 text-[10px]">
      <span className="size-1.5 rounded-full bg-emerald-500" />
      已保存登录态
    </Badge>
  ) : (
    <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
      未登录
    </Badge>
  );

  const siteStatus = (id: "4kvm" | "cilixiong" | "youtube") =>
    connectivity?.report?.sources.find((item) => item.id === id);

  const advancedFields = (
    <div className="flex flex-col gap-3.5">
      <div className="flex flex-col gap-1.5">
        <label className="text-xs font-medium text-foreground">电脑局域网网卡 IP</label>
        <Select value={lanSelection} onValueChange={setLanSelection}>
          <SelectTrigger aria-label="电脑局域网网卡 IP" className={cn(isTouch && "h-10 text-sm")}>
            <SelectValue placeholder="自动探测物理网卡" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={AUTO_LAN_VALUE}>
              自动探测{resolvedLanIp ? `（当前：${resolvedLanIp}）` : ""}
            </SelectItem>
            {hasCustomSavedIp ? (
              <SelectItem value={lanSelection}>{lanSelection}（已保存）</SelectItem>
            ) : null}
            {candidates.map((candidate) => (
              <SelectItem key={candidate.ip} value={candidate.ip}>
                {candidate.ip} ({candidate.interface}
                {candidate.virtual ? " · 虚拟网卡" : ""})
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      <div className="flex flex-col gap-1.5">
        <label htmlFor="cfgTorrCache" className="text-xs font-medium text-foreground">
          TorrServer 内存缓存大小 (MB)
        </label>
        <Input
          id="cfgTorrCache"
          type="number"
          min={64}
          max={8192}
          step={128}
          value={cacheMb}
          onChange={(e) => setCacheMb(e.target.value)}
          className={cn(isTouch && "h-10 text-sm")}
        />
      </div>

      <div className="space-y-2.5 rounded-xl border border-border bg-muted/25 p-3">
        <p className="text-xs font-semibold text-foreground">
          内置影视资源站点（域名更换时可随时修改）
        </p>
        <div className="flex flex-col gap-1">
          <div className="flex items-center justify-between gap-2">
            <label htmlFor="cfg4kvmUrl" className="text-[11px] font-medium text-muted-foreground">
              4k影视（在线秒播）
            </label>
            <SiteProbeHint status={siteStatus("4kvm")} checking={Boolean(connectivity?.checking)} />
          </div>
          <Input
            id="cfg4kvmUrl"
            type="url"
            value={catalog4kvmUrl}
            onChange={(e) => setCatalog4kvmUrl(e.target.value)}
            placeholder="https://www.4kvm.net"
            className={cn(isTouch ? "h-10 text-sm" : "h-8 text-xs")}
          />
        </div>
        <div className="flex flex-col gap-1">
          <div className="flex items-center justify-between gap-2">
            <label htmlFor="cfgCilixiongUrl" className="text-[11px] font-medium text-muted-foreground">
              磁力熊（豆瓣高分与磁力）
            </label>
            <SiteProbeHint status={siteStatus("cilixiong")} checking={Boolean(connectivity?.checking)} />
          </div>
          <Input
            id="cfgCilixiongUrl"
            type="url"
            value={catalogCilixiongUrl}
            onChange={(e) => setCatalogCilixiongUrl(e.target.value)}
            placeholder="https://www.cilixiong.org"
            className={cn(isTouch ? "h-10 text-sm" : "h-8 text-xs")}
          />
        </div>
      </div>
    </div>
  );

  return (
    <ResponsiveModal
      open={open}
      onOpenChange={onOpenChange}
      title={
        <>
          <Settings2 className="size-4 text-primary" />
          <span>网关与登录设置</span>
        </>
      }
      description={
        isTouch
          ? "查看网站登录状态，默认开箱即用。"
          : "管理网站登录会话、电脑局域网网卡 IP 与磁力内存缓存大小。"
      }
    >
      {loading ? (
        <div className="py-6 text-center text-xs text-muted-foreground">正在读取网关配置...</div>
      ) : isTouch ? (
        <div className="flex flex-col gap-3.5">
          <div className="space-y-2 rounded-xl border border-border bg-muted/35 p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 text-sm font-medium text-foreground">
                <KeyRound className="size-4 text-muted-foreground" />
                网站登录状态
              </span>
              {authBadge}
            </div>
            <p className="text-xs leading-relaxed text-muted-foreground">
              {authStatus && !authStatus.chrome_available
                ? "网关电脑暂未检测到正式版 Google Chrome，请先在电脑端安装。"
                : "网站账号登录仅在网关电脑的 Chrome 中完成，手机和平板端会自动复用登录状态。"}
            </p>
          </div>

          <button
            type="button"
            aria-expanded={showAdvanced}
            onClick={() => setShowAdvanced((prev) => !prev)}
            className="flex h-11 w-full cursor-pointer items-center justify-between rounded-xl border border-border bg-card px-3.5 text-left text-xs font-medium text-foreground transition-colors hover:bg-muted/50"
          >
            <span>高级设置（仅排查时修改）</span>
            <ChevronDown
              className={cn(
                "size-4 shrink-0 text-muted-foreground transition-transform",
                showAdvanced && "rotate-180"
              )}
            />
          </button>

          {showAdvanced ? <div className="space-y-3.5 pt-0.5">{advancedFields}</div> : null}

          <div className="flex gap-2 pt-1">
            {showAdvanced ? (
              <>
                <Button
                  type="button"
                  variant="outline"
                  className="h-11 flex-1 text-sm"
                  onClick={() => onOpenChange(false)}
                >
                  取消
                </Button>
                <Button
                  type="button"
                  className="h-11 flex-1 text-sm"
                  onClick={() => void handleSave()}
                  disabled={saving}
                >
                  <Save className="size-4" />
                  {saving ? "保存中..." : "保存设置"}
                </Button>
              </>
            ) : (
              <Button
                type="button"
                variant="outline"
                className="h-11 w-full text-sm"
                onClick={() => onOpenChange(false)}
              >
                关闭
              </Button>
            )}
          </div>
        </div>
      ) : (
        <div className="flex flex-col gap-3.5">
          <div className="space-y-2.5 rounded-xl border border-border bg-muted/35 p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-foreground">
                <KeyRound className="size-3.5 text-muted-foreground" />
                网站登录会话
              </span>
              <div className="flex items-center gap-1">{authBadge}</div>
            </div>
            <p className="text-pretty text-[11px] leading-snug text-muted-foreground">
              {authStatus && !authStatus.chrome_available
                ? "网关电脑暂未检测到可用 Chrome，请确认已安装正式版 Google Chrome。"
                : "独立保存网站 Cookie 与登录态，后台解析自动复用，不影响常用浏览器。"}
            </p>
            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                type="button"
                size="sm"
                variant={authStatus?.window_open ? "outline" : "secondary"}
                className="h-8 text-xs"
                disabled={authBusy || (authStatus !== null && !authStatus.chrome_available)}
                onClick={() => void onOpenAuthWindow()}
              >
                {authBusy ? <Loader2 className="size-3.5 animate-spin" /> : <KeyRound className="size-3.5" />}
                在电脑打开登录窗口
              </Button>
              <Button
                type="button"
                size="sm"
                variant={authStatus?.window_open ? "default" : "outline"}
                className="h-8 text-xs"
                disabled={authBusy}
                onClick={() => void onCompleteAuth()}
              >
                <CheckCircle2 className="size-3.5" />
                我已登录完成
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                className="h-8 text-xs text-muted-foreground hover:bg-destructive/15 hover:text-destructive"
                disabled={authBusy || !hasStoredAuth}
                onClick={() => void onClearAuth()}
              >
                <Trash2 className="size-3.5" />
                清除登录数据
              </Button>
            </div>
          </div>

          {advancedFields}

          <div className="flex justify-end gap-2 pt-1">
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              取消
            </Button>
            <Button type="button" onClick={() => void handleSave()} disabled={saving}>
              <Save className="size-3.5" />
              {saving ? "保存中..." : "保存设置"}
            </Button>
          </div>
        </div>
      )}
    </ResponsiveModal>
  );
}
