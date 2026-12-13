import { useState } from "react";
import { Activity, AlertTriangle } from "lucide-react";
import { formatBytes, formatStreamHealthLine, type StreamHealth } from "@sniffcast/shared";

function label(height: number): string {
  if (height === 2160) return "4K";
  if (height === 1440) return "2K";
  return `${height}p`;
}

interface Props {
  health: StreamHealth;
  online: boolean;
  transitioning: boolean;
}

export function YouTubeStreamStatus({ health, online, transitioning }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const choices = (health.available_heights ?? []).filter(
    (h) => [2160, 1440, 1080, 720].includes(h) || h === health.height
  );
  const waiting = transitioning && health.prefetch_paused;
  const hint = error || (waiting
    ? "电视仍在缓冲。如果长时间没有画面，请重新投屏。"
    : health.hint?.trim());
  const target = formatBytes(health.target_bps);
  const summary = formatStreamHealthLine(health);

  async function switchQuality(height: number) {
    if (busy || height === health.height) return;
    setBusy(true);
    setError("");
    try {
      const result = await chrome.runtime.sendMessage({
        type: "SWITCH_YOUTUBE_QUALITY",
        sessionId: health.session_id,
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
    <>
      <div className={`sc-stream-health ${hint || health.status !== "healthy" ? "degraded" : "healthy"}`}>
        {health.height && health.height > 0 ? (
          choices.length > 1 && health.session_id ? (
            <select
              data-no-drag="true"
              className="sc-quality"
              aria-label="切换 YouTube 画质"
              title="切换画质并从当前进度重新投屏"
              value={health.height}
              disabled={busy || !online}
              onChange={(event) => void switchQuality(Number(event.target.value))}
            >
              {choices.map((height) => (
                <option key={height} value={height}>{label(height)}</option>
              ))}
            </select>
          ) : <strong>{label(health.height)}</strong>
        ) : <Activity size={11} strokeWidth={2.2} />}
        <span title={`最近 3 秒缓存速度 ÷ 预计播放需求（${target}/s）。1× 表示速度刚好够用。`}>
          {busy ? "正在切换画质…" : summary}
        </span>
      </div>
      {hint && (
        <div className="sc-health-hint" role="status">
          <span className="sc-health-hint-icon" aria-hidden="true">
            <AlertTriangle size={12} strokeWidth={2.2} />
          </span>
          <span className="sc-health-hint-text">{hint}</span>
        </div>
      )}
    </>
  );
}
