import { useCallback, useEffect, useState } from "react";
import { CAPABILITY_LABELS, type DeviceCapabilities } from "@sniffcast/shared";
import { Cpu, RefreshCw } from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@sniffcast/ui/dialog";
import { cn } from "@sniffcast/ui/utils";
import { remoteApi } from "@/modules/hooks/client";

interface CapabilitiesDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function CapabilitiesDialog({
  open,
  onOpenChange,
}: CapabilitiesDialogProps) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<DeviceCapabilities | null>(null);

  const loadCapabilities = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await remoteApi.getCapabilities(true);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setData(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (open) {
      void loadCapabilities();
    }
  }, [open, loadCapabilities]);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Cpu className="size-4 text-primary" />
            <span>投屏设备 DLNA 解码能力 (GetProtocolInfo)</span>
          </DialogTitle>
          <DialogDescription>
            查询电视媒体渲染器声明的容器、编码与字幕协议支持情况。
          </DialogDescription>
        </DialogHeader>

        {loading ? (
          <div className="py-8 text-center text-xs text-muted-foreground">
            正在向电视查询 GetProtocolInfo...
          </div>
        ) : error ? (
          <div className="flex flex-col items-center gap-3 rounded-xl border border-destructive/30 bg-destructive/10 px-4 py-6 text-center">
            <p className="text-xs text-destructive">{error}</p>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void loadCapabilities()}
            >
              <RefreshCw className="size-3.5" />
              重试查询
            </Button>
          </div>
        ) : data ? (
          <div className="flex flex-col gap-3">
            <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
              <span>
                设备：
                <strong className="font-medium text-foreground">
                  {data.device?.name || "当前设备"}
                </strong>
                （共 {data.sink_count} 条 Sink 协议）
              </span>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => void loadCapabilities()}
                disabled={loading}
              >
                <RefreshCw
                  className={cn("size-3.5", loading && "animate-spin")}
                />
                刷新
              </Button>
            </div>

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {CAPABILITY_LABELS.map(({ key, label }) => {
                const supported = Boolean(data.summary?.[key]);
                return (
                  <div
                    key={key}
                    className="flex items-center justify-between gap-2 rounded-lg border border-border bg-muted/50 px-2.5 py-1.5 text-xs"
                  >
                    <span className="text-foreground">{label}</span>
                    <Badge variant={supported ? "success" : "outline"}>
                      {supported ? "✓ 支持" : "— 未声明"}
                    </Badge>
                  </div>
                );
              })}
            </div>

            <div className="flex flex-col gap-1.5">
              <span className="text-[11px] text-muted-foreground">
                原始 Sink 列表（部分电视未声明但实际硬解支持，以实测为准）：
              </span>
              <pre className="max-h-56 overflow-y-auto rounded-lg border border-border bg-muted/50 p-2.5 font-mono text-[11px] leading-relaxed break-all whitespace-pre-wrap text-muted-foreground">
                {(data.sink ?? []).join("\n") || "（无 Sink 协议数据）"}
              </pre>
            </div>
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
