import { useCallback, useEffect, useState } from "react";
import { CAPABILITY_LABELS, type DeviceCapabilities } from "@sniffcast/shared";
import { ChevronDown, Cpu, RefreshCw } from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { cn } from "@sniffcast/ui/utils";
import { remoteApi } from "@/modules/hooks/client";
import { ResponsiveModal } from "@/modules/viewport/ResponsiveModal";
import { useViewport } from "@/modules/viewport/useViewport";

interface CapabilitiesDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function CapabilitiesDialog({
  open,
  onOpenChange,
}: CapabilitiesDialogProps) {
  const { isDesktop } = useViewport();
  const isTouch = !isDesktop;
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<DeviceCapabilities | null>(null);
  const [showRaw, setShowRaw] = useState(false);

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
      setShowRaw(false);
      void loadCapabilities();
    }
  }, [open, loadCapabilities]);

  return (
    <ResponsiveModal
      open={open}
      onOpenChange={onOpenChange}
      desktopClassName="max-w-xl"
      title={
        <>
          <Cpu className="size-4 text-primary" />
          <span>
            {isTouch
              ? "设备解码能力"
              : "投屏设备 DLNA 解码能力 (GetProtocolInfo)"}
          </span>
        </>
      }
      description={
        isTouch
          ? "查看当前投屏设备支持的视频与字幕格式。"
          : "查询电视媒体渲染器声明的容器、编码与字幕协议支持情况。"
      }
    >
      {loading ? (
        <div className="py-8 text-center text-xs text-muted-foreground">
          {isTouch
            ? "正在检测设备支持情况..."
            : "正在向电视查询 GetProtocolInfo..."}
        </div>
      ) : error ? (
        <div className="flex flex-col items-center gap-3 rounded-xl border border-destructive/30 bg-destructive/10 px-4 py-6 text-center">
          <p className="break-words text-xs text-destructive">{error}</p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className={cn(isTouch && "h-10 px-4 text-sm")}
            onClick={() => void loadCapabilities()}
          >
            <RefreshCw className="size-3.5" />
            重试查询
          </Button>
        </div>
      ) : data ? (
        <div className="flex min-w-0 flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
            <span className="min-w-0 break-words">
              设备：
              <strong className="font-medium text-foreground">
                {data.device?.name || "当前设备"}
              </strong>
              {isTouch
                ? `（共 ${data.sink_count} 项协议）`
                : `（共 ${data.sink_count} 条 Sink 协议）`}
            </span>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className={cn(isTouch && "h-10 px-3 text-sm")}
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
                  className={cn(
                    "flex items-center justify-between gap-2 rounded-lg border border-border bg-muted/50 px-3 text-xs",
                    isTouch ? "min-h-10 py-2" : "py-1.5"
                  )}
                >
                  <span className="min-w-0 truncate text-foreground">
                    {label}
                  </span>
                  <Badge
                    variant={supported ? "success" : "outline"}
                    className="shrink-0"
                  >
                    {supported ? "✓ 支持" : "— 未声明"}
                  </Badge>
                </div>
              );
            })}
          </div>

          {isTouch ? (
            <div className="flex flex-col gap-2">
              <button
                type="button"
                aria-expanded={showRaw}
                onClick={() => setShowRaw((prev) => !prev)}
                className="flex h-10 w-full cursor-pointer items-center justify-between rounded-lg border border-border bg-card px-3 text-left text-xs font-medium text-muted-foreground transition-colors hover:bg-muted/50 hover:text-foreground"
              >
                <span>查看原始协议列表</span>
                <ChevronDown
                  className={cn(
                    "size-4 shrink-0 transition-transform",
                    showRaw && "rotate-180"
                  )}
                />
              </button>
              {showRaw ? (
                <pre className="max-h-52 overflow-y-auto rounded-lg border border-border bg-muted/50 p-2.5 font-mono text-[11px] leading-relaxed break-all whitespace-pre-wrap text-muted-foreground">
                  {(data.sink ?? []).join("\n") || "（无协议数据）"}
                </pre>
              ) : null}
            </div>
          ) : (
            <div className="flex flex-col gap-1.5">
              <span className="text-[11px] text-muted-foreground">
                原始 Sink 列表（部分电视未声明但实际硬解支持，以实测为准）：
              </span>
              <pre className="max-h-56 overflow-y-auto rounded-lg border border-border bg-muted/50 p-2.5 font-mono text-[11px] leading-relaxed break-all whitespace-pre-wrap text-muted-foreground">
                {(data.sink ?? []).join("\n") || "（无 Sink 协议数据）"}
              </pre>
            </div>
          )}
        </div>
      ) : null}
    </ResponsiveModal>
  );
}
