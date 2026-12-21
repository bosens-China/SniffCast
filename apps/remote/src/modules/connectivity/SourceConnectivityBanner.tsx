import type { CatalogSiteConnectivityStatus } from "@sniffcast/shared";
import { RefreshCw, Settings2, X } from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { cn } from "@sniffcast/ui/utils";

interface SourceConnectivityBannerProps {
  unreachable: CatalogSiteConnectivityStatus[];
  checking: boolean;
  dismissed: boolean;
  onRecheck: () => void;
  onOpenSettings: () => void;
  onDismiss: () => void;
}

export function SourceConnectivityBanner({
  unreachable,
  checking,
  dismissed,
  onRecheck,
  onOpenSettings,
  onDismiss,
}: SourceConnectivityBannerProps) {
  if (dismissed || unreachable.length === 0) return null;

  const summary = unreachable
    .map((item) => (item.error ? `${item.label}（${item.error}）` : item.label))
    .join("、");

  return (
    <div
      role="status"
      aria-live="polite"
      className="mb-4 flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-border bg-card px-3.5 py-2.5 text-xs shadow-2xs"
    >
      <div className="flex min-w-0 flex-1 items-center gap-2.5">
        <span className="size-2 shrink-0 rounded-full bg-amber-500" />
        <p className="min-w-0 leading-snug text-foreground">
          <span className="font-medium">部分片源暂无法连接：</span>
          <span className="text-muted-foreground">{summary}。请确认网络代理是否开启，或在设置中更换域名。</span>
        </p>
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="h-7 gap-1 px-2.5 text-xs"
          disabled={checking}
          onClick={onRecheck}
        >
          <RefreshCw className={cn("size-3", checking && "animate-spin")} />
          重新检测
        </Button>
        <Button
          type="button"
          size="sm"
          variant="secondary"
          className="h-7 gap-1 px-2.5 text-xs"
          onClick={onOpenSettings}
        >
          <Settings2 className="size-3" />
          检查设置
        </Button>
        <Button
          type="button"
          size="icon-sm"
          variant="ghost"
          className="size-7 text-muted-foreground hover:text-foreground"
          onClick={onDismiss}
          title="关闭提示"
          aria-label="关闭片源连接提示"
        >
          <X className="size-3.5" />
        </Button>
      </div>
    </div>
  );
}

export function SiteProbeHint({
  status,
  checking,
}: {
  status?: CatalogSiteConnectivityStatus;
  checking: boolean;
}) {
  if (checking && !status) {
    return <span className="text-[10px] text-muted-foreground">检测中…</span>;
  }
  if (!status) return null;
  if (status.ok) {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] text-muted-foreground tabular-nums">
        <span className="size-1.5 rounded-full bg-emerald-500" />
        正常{status.latency_ms !== null ? ` ${Math.round(status.latency_ms)}ms` : ""}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 text-[10px] text-amber-600 dark:text-amber-500">
      <span className="size-1.5 rounded-full bg-amber-500" />
      {status.error || "无法连接"}
    </span>
  );
}
