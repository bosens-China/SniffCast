import { useState } from "react";
import { Activity, AlertTriangle } from "lucide-react";
import {
  SWITCHABLE_YOUTUBE_HEIGHTS,
  formatBytes,
  formatHeightLabel,
  formatStreamHealthLine,
  type StreamHealth,
} from "@sniffcast/shared";
import { sendMessage } from "@/lib/runtime/messaging";
import { cn } from "@sniffcast/ui/utils";

interface Props {
  health: StreamHealth;
  online: boolean;
  transitioning: boolean;
}

export function YouTubeStreamStatus({ health, online, transitioning }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const choices = (health.available_heights ?? []).filter(
    (h) => SWITCHABLE_YOUTUBE_HEIGHTS.includes(h) || h === health.height
  );
  const waiting = transitioning && health.prefetch_paused;
  const hint =
    error ||
    (waiting
      ? "电视仍在缓冲。如果长时间没有画面，请重新投屏。"
      : health.hint?.trim());
  const target = formatBytes(health.target_bps);
  const summary = formatStreamHealthLine(health);
  const isDegraded = Boolean(hint) || health.status !== "healthy";

  async function switchQuality(height: number) {
    if (busy || height === health.height) return;
    setBusy(true);
    setError("");
    try {
      const result = await sendMessage("SWITCH_YOUTUBE_QUALITY", {
        sessionId: health.session_id || "",
        height,
      });
      if (!result?.ok) setError(result?.error || "切换画质失败，请重试");
    } catch {
      setError("未能连接扩展，请刷新页面后重试");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-center gap-1.5 text-[11px] font-medium text-muted-foreground tabular-nums">
        {health.height && health.height > 0 ? (
          <>
            <span
              className={cn(
                "size-1.5 shrink-0 rounded-full",
                isDegraded ? "bg-amber-500" : "bg-emerald-500"
              )}
              aria-hidden="true"
            />
            {choices.length > 1 && health.session_id ? (
              <select
                data-no-drag="true"
                className="h-6 max-w-[76px] shrink-0 cursor-pointer rounded-md border border-border bg-secondary px-1.5 text-[11px] font-semibold text-foreground outline-none transition-colors hover:bg-secondary/80 focus:ring-1 focus:ring-ring disabled:cursor-not-allowed disabled:opacity-50"
                aria-label="切换 YouTube 画质"
                title="切换画质并从当前进度重新投屏"
                value={health.height}
                disabled={busy || !online}
                onChange={(event) => void switchQuality(Number(event.target.value))}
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
          title={`最近 3 秒缓存速度 ÷ 预计播放需求（${target}/s）。1× 表示速度刚好够用。`}
        >
          {busy ? "正在切换画质…" : summary}
        </span>
      </div>
      {hint ? (
        <div
          className="flex items-start gap-1.5 rounded-lg border border-border bg-muted/60 px-2 py-1.5 text-[11px] leading-snug font-medium text-foreground"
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
