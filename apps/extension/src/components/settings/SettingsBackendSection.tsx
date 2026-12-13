import { useEffect, useState } from "react";
import { ChevronDown, SlidersHorizontal } from "lucide-react";
import {
  DEFAULT_TORRSERVER_CACHE_MB,
  type GatewayConfigResponse,
} from "@sniffcast/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { cn } from "@/lib/utils";

interface SettingsBackendSectionProps {
  gatewayConfig: GatewayConfigResponse;
  onSave: (patch: { lan_ip?: string; torrserver_cache_mb?: number }) => void;
}

export function SettingsBackendSection({
  gatewayConfig,
  onSave,
}: SettingsBackendSectionProps) {
  const [open, setOpen] = useState(false);
  const [lanIp, setLanIp] = useState(gatewayConfig.config.lan_ip || "");
  const [cacheMb, setCacheMb] = useState(
    String(gatewayConfig.config.torrserver_cache_mb || DEFAULT_TORRSERVER_CACHE_MB)
  );

  useEffect(() => {
    setLanIp(gatewayConfig.config.lan_ip || "");
    setCacheMb(
      String(
        gatewayConfig.config.torrserver_cache_mb || DEFAULT_TORRSERVER_CACHE_MB
      )
    );
  }, [gatewayConfig]);

  return (
    <div className="rounded-xl border border-border overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-2 px-2.5 py-2 text-left hover:bg-muted/40 transition-colors cursor-pointer"
      >
        <span className="flex items-center gap-1.5 text-xs font-medium">
          <SlidersHorizontal className="size-3.5 text-muted-foreground" />
          后端网关参数
        </span>
        <div className="flex items-center gap-1.5 shrink-0">
          <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
            {gatewayConfig.resolved_lan_ip}
          </Badge>
          <ChevronDown
            className={cn(
              "size-3.5 text-muted-foreground transition-transform",
              open && "rotate-180"
            )}
          />
        </div>
      </button>

      {open && (
        <div className="space-y-2 border-t border-border/70 px-2.5 py-2">
          <div className="space-y-1">
            <label className="text-[11px] text-muted-foreground">
              物理局域网网卡 IP
            </label>
            <Select
              value={lanIp || "__auto__"}
              onValueChange={(v) => setLanIp(v === "__auto__" ? "" : v)}
            >
              <SelectTrigger className="h-7.5 text-xs">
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

          <div className="flex items-end gap-2">
            <div className="flex-1 space-y-1">
              <label className="text-[11px] text-muted-foreground">
                磁力内存缓存 (MB)
              </label>
              <Input
                type="number"
                value={cacheMb}
                onChange={(e) => setCacheMb(e.target.value)}
                className="h-7.5 text-xs"
              />
            </div>
            <Button
              size="sm"
              className="h-7.5 px-3"
              onClick={() =>
                onSave({
                  lan_ip: lanIp,
                  torrserver_cache_mb:
                    Number(cacheMb) || DEFAULT_TORRSERVER_CACHE_MB,
                })
              }
            >
              保存配置
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
