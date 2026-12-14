import { useState } from "react";
import {
  formatBytes,
  formatHeightLabel,
  formatStreamHealthLine,
  heightToYouTubeQuality,
  type PlaybackStatus,
  type StreamHealth,
} from "@sniffcast/shared";
import { Activity, AlertTriangle } from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { cn } from "@sniffcast/ui/utils";
import { remoteApi } from "@/modules/hooks/client";
import { getSwitchableYouTubeHeights } from "@/modules/sniff/helpers";

interface RemoteYouTubeStreamStatusProps {
  health: StreamHealth;
  upstreamUrl?: string;
  mediaTitle?: string;
  online: boolean;
  transitioning: boolean;
  onStatusUpdated: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function RemoteYouTubeStreamStatus({
  health,
  upstreamUrl,
  mediaTitle,
  online,
  transitioning,
  onStatusUpdated,
  onToast,
}: RemoteYouTubeStreamStatusProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const choices = getSwitchableYouTubeHeights(health);
  const canSwitch =
    choices.length > 1 && Boolean(health.session_id) && Boolean(upstreamUrl);
  const waiting = transitioning && health.prefetch_paused;
  const hint =
    error ||
    (waiting
      ? "投屏设备仍在缓冲。如果长时间没有画面，请重新投屏。"
      : health.hint?.trim());
  const target = formatBytes(health.target_bps);
  const summary = formatStreamHealthLine(health);
  const isDegraded = Boolean(hint) || health.status !== "healthy";

  const handleSwitchQuality = async (height: number) => {
    if (busy || height === health.height || !upstreamUrl || !health.session_id) {
      return;
    }
    const quality = heightToYouTubeQuality(height);
    if (!quality) return;

    setBusy(true);
    setError("");
    try {
      const next = await remoteApi.castYouTube({
        url: upstreamUrl,
        title: mediaTitle,
        quality,
        resume_session_id: health.session_id,
        sponsorblock: true,
      });
      onStatusUpdated(next);
      onToast(`已切换画质至 ${formatHeightLabel(height)}`);
    } catch (err) {
      const message =
        err instanceof Error ? err.message : "切换画质失败，请重试";
      setError(message);
      onToast(message, true);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-1.5 rounded-xl border border-border bg-muted/45 px-2.5 py-2">
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <div className="flex min-w-0 items-center gap-1.5 text-[11px] font-medium tabular-nums">
          {health.height && health.height > 0 ? (
            <>
              <span
                className={cn(
                  "size-1.5 shrink-0 rounded-full",
                  isDegraded ? "bg-amber-500" : "bg-emerald-500"
                )}
                aria-hidden="true"
              />
              {canSwitch ? (
                <select
                  className="h-6 max-w-[78px] shrink-0 cursor-pointer rounded-md border border-border bg-secondary px-1.5 text-[11px] font-semibold text-foreground outline-none transition-colors hover:bg-secondary/80 focus:ring-1 focus:ring-ring disabled:cursor-not-allowed disabled:opacity-50"
                  aria-label="切换 YouTube 画质"
                  title="切换画质并尽量从当前进度接续"
                  value={health.height}
                  disabled={busy || !online}
                  onChange={(event) =>
                    void handleSwitchQuality(Number(event.target.value))
                  }
                >
                  {choices.map((height) => (
                    <option key={height} value={height}>
                      {formatHeightLabel(height)}
                    </option>
                  ))}
                </select>
              ) : (
                <strong className="shrink-0 font-semibold text-foreground">
                  {formatHeightLabel(health.height)}
                </strong>
              )}
            </>
          ) : (
            <Activity
              className={cn(
                "size-3 shrink-0",
                isDegraded ? "text-amber-500" : "text-emerald-500"
              )}
            />
          )}

          <span
            className={cn(
              "min-w-0 leading-snug break-words",
              isDegraded ? "text-foreground" : "text-muted-foreground"
            )}
            title={
              target
                ? `最近 3 秒缓存速度 ÷ 预计播放需求（${target}/s）`
                : undefined
            }
          >
            {busy ? "正在切换画质..." : summary}
          </span>
        </div>

        <Badge variant="outline" className="shrink-0 px-1.5 py-0 text-[10px]">
          {health.route === "proxy" ? "代理" : "直连"}
        </Badge>
      </div>

      {hint ? (
        <div
          className="flex items-start gap-1.5 rounded-lg border border-border bg-background/80 px-2 py-1.5 text-[11px] leading-snug font-medium text-foreground"
          role="status"
        >
          <AlertTriangle
            className="mt-0.5 size-3 shrink-0 text-amber-500"
            aria-hidden="true"
          />
          <span className="min-w-0 flex-1 break-words">{hint}</span>
        </div>
      ) : null}
    </div>
  );
}
