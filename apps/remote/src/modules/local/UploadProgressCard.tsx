import { Loader2 } from "lucide-react";
import { formatBytes, type UploadGoal } from "@sniffcast/shared";
import { Button } from "@sniffcast/ui/button";
import { cn } from "@sniffcast/ui/utils";

interface UploadProgressCardProps {
  busy: string;
  progress: { loaded: number; size: number; speed: number } | null;
  label: string;
  large: boolean;
  playing: boolean;
  goal: UploadGoal | null;
  changing: boolean;
  tailReady: boolean;
  isTouch: boolean;
  onCancel: () => void;
  onDetach: () => void;
  onChangeGoal: (next: UploadGoal) => void;
  onCollapse: () => void;
}

export function UploadProgressCard({
  busy,
  progress,
  label,
  large,
  playing,
  goal,
  changing,
  tailReady,
  isTouch,
  onCancel,
  onDetach,
  onChangeGoal,
  onCollapse,
}: UploadProgressCardProps) {
  const percent = progress && progress.size > 0
    ? Math.min(100, Math.floor((progress.loaded / progress.size) * 100))
    : 0;
  const actionClass = isTouch ? "h-10 px-4 text-xs" : "";
  const actionSize = isTouch ? "default" : "sm";

  return (
    <div
      className={cn(
        "space-y-3 rounded-xl border bg-muted/20 text-xs",
        isTouch ? "p-4" : "p-3.5",
      )}
      role="status"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2 font-medium text-foreground">
          {!tailReady && <Loader2 className="size-4 shrink-0 animate-spin" />}
          <span className="truncate">{label} · {busy}</span>
        </div>
        {progress && (
          <span className="shrink-0 text-xs font-semibold tabular-nums text-foreground">
            {percent}%
          </span>
        )}
      </div>

      {progress && (
        <>
          <progress
            aria-label="整份文件已上传比例"
            className={cn(
              "w-full appearance-none overflow-hidden rounded-full bg-muted [&::-moz-progress-bar]:bg-foreground [&::-webkit-progress-bar]:bg-muted [&::-webkit-progress-value]:bg-foreground",
              isTouch ? "h-2" : "h-1.5",
            )}
            max={progress.size}
            value={progress.loaded}
          />
          <div className="flex flex-wrap items-center justify-between gap-2 text-muted-foreground">
            <span className="tabular-nums">
              已传 {formatBytes(progress.loaded) || "0 B"} / {formatBytes(progress.size)}
              {progress.speed > 0 && ` · ${formatBytes(progress.speed)}/s`}
            </span>
          </div>
          <p className="leading-5 text-muted-foreground">
            {tailReady
              ? "已可锁屏看到结尾；回看缺失片段时请返回此页面。结束传输后，回看需重新选文件。"
              : "传输时请保持亮屏，并让网页留在前台。"}
            {playing && !tailReady && "取消上传会中断播放。"}
          </p>

          {large && playing && goal !== "all" && (
            <div className="space-y-2 border-t border-border pt-3">
              {!tailReady && (
                <p className="text-muted-foreground">
                  {changing
                    ? "正在定位播放位置…"
                    : goal
                      ? "正在补齐当前进度到结尾的内容"
                      : "想锁屏观看？选择要上传的范围"}
                </p>
              )}
              <div className="flex flex-wrap gap-2">
                {!goal && (
                  <Button
                    type="button"
                    variant="outline"
                    size={actionSize}
                    className={actionClass}
                    disabled={changing}
                    onClick={() => onChangeGoal("remaining")}
                  >
                    上传剩余部分
                  </Button>
                )}
                <Button
                  type="button"
                  size={actionSize}
                  className={actionClass}
                  disabled={changing}
                  onClick={() => onChangeGoal("all")}
                >
                  上传完整视频
                </Button>
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2 pt-1">
            {!tailReady && (
              <Button
                type="button"
                variant="outline"
                size={actionSize}
                className={actionClass}
                onClick={onCancel}
              >
                取消上传
              </Button>
            )}
            {playing && (
              <Button
                type="button"
                variant="secondary"
                size={actionSize}
                className={actionClass}
                onClick={onCollapse}
              >
                收起面板
              </Button>
            )}
            {tailReady && (
              <Button
                type="button"
                variant="ghost"
                size={actionSize}
                className={actionClass}
                onClick={onDetach}
              >
                结束手机传输
              </Button>
            )}
          </div>
        </>
      )}
    </div>
  );
}
