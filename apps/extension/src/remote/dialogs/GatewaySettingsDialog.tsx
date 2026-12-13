import { useCallback, useEffect, useState } from "react";
import {
  DEFAULT_TORRSERVER_CACHE_MB,
  type NetworkCandidate,
} from "@sniffcast/shared";
import { Save, Settings2 } from "lucide-react";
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
import { remoteApi } from "../client";

interface GatewaySettingsDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSaved: () => void;
  onToast: (message: string, isError?: boolean) => void;
}

const AUTO_LAN_VALUE = "__auto__";

export function GatewaySettingsDialog({
  open,
  onOpenChange,
  onSaved,
  onToast,
}: GatewaySettingsDialogProps) {
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [resolvedLanIp, setResolvedLanIp] = useState("");
  const [candidates, setCandidates] = useState<NetworkCandidate[]>([]);
  const [lanSelection, setLanSelection] = useState(AUTO_LAN_VALUE);
  const [cacheMb, setCacheMb] = useState(String(DEFAULT_TORRSERVER_CACHE_MB));

  const loadConfig = useCallback(async () => {
    setLoading(true);
    try {
      const res = await remoteApi.getConfig();
      setResolvedLanIp(res.resolved_lan_ip || "");
      setCandidates(res.network_candidates ?? []);
      const currentIp = res.config.lan_ip?.trim() || "";
      setLanSelection(currentIp ? currentIp : AUTO_LAN_VALUE);
      setCacheMb(
        String(res.config.torrserver_cache_mb || DEFAULT_TORRSERVER_CACHE_MB)
      );
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setLoading(false);
    }
  }, [onToast]);

  useEffect(() => {
    if (open) {
      void loadConfig();
    }
  }, [open, loadConfig]);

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
    lanSelection !== AUTO_LAN_VALUE &&
    !candidates.some((c) => c.ip === lanSelection);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Settings2 className="size-4 text-primary" />
            <span>网关设置</span>
          </DialogTitle>
          <DialogDescription>
            配置电脑局域网网卡 IP 与磁力流媒体内存缓存大小。
          </DialogDescription>
        </DialogHeader>

        {loading ? (
          <div className="py-6 text-center text-xs text-muted-foreground">
            正在读取网关配置...
          </div>
        ) : (
          <div className="flex flex-col gap-3.5">
            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-medium text-foreground">
                电脑局域网网卡 IP（留空自动探测物理网卡）
              </label>
              <Select value={lanSelection} onValueChange={setLanSelection}>
                <SelectTrigger aria-label="电脑局域网网卡 IP">
                  <SelectValue placeholder="自动探测物理网卡" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={AUTO_LAN_VALUE}>
                    自动探测
                    {resolvedLanIp ? `（当前：${resolvedLanIp}）` : ""}
                  </SelectItem>
                  {hasCustomSavedIp && (
                    <SelectItem value={lanSelection}>
                      {lanSelection}（已保存）
                    </SelectItem>
                  )}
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
              <label
                htmlFor="cfgTorrCache"
                className="text-xs font-medium text-foreground"
              >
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
              />
            </div>

            <div className="flex justify-end gap-2 pt-1">
              <Button
                type="button"
                variant="outline"
                onClick={() => onOpenChange(false)}
              >
                取消
              </Button>
              <Button
                type="button"
                onClick={() => void handleSave()}
                disabled={saving}
              >
                <Save className="size-3.5" />
                {saving ? "保存中..." : "保存设置"}
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
