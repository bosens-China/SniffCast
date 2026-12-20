import type { BrowserAuthStatus } from "@sniffcast/shared";
import {
  AlertTriangle,
  ExternalLink,
  KeyRound,
  Loader2,
  RefreshCw,
  Square,
  X,
} from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent } from "@sniffcast/ui/card";
import type { InlineCastTask } from "./useInlineCast";

interface InlineCastBannerProps {
  task: InlineCastTask | null;
  authStatus: BrowserAuthStatus | null;
  authBusy: boolean;
  onCancel: () => Promise<void>;
  onDismiss: () => void;
  onRetry: () => Promise<void>;
  onOpenSniffWorkspace: () => void;
  onOpenAuth: (url?: string) => Promise<void>;
  onCompleteAuthAndRetry: () => Promise<void>;
}

export function InlineCastBanner({
  task,
  authStatus,
  authBusy,
  onCancel,
  onDismiss,
  onRetry,
  onOpenSniffWorkspace,
  onOpenAuth,
  onCompleteAuthAndRetry,
}: InlineCastBannerProps) {
  if (!task) return null;

  const isBusy = task.status === "running" || task.status === "casting";
  const isAuth = task.status === "auth_required";
  const windowOpen = Boolean(authStatus?.window_open);

  return (
    <Card
      className={
        isAuth
          ? "mb-3 border-amber-500/40 bg-card shadow-xs"
          : task.status === "error"
            ? "mb-3 border-destructive/40 bg-destructive/5 shadow-xs"
            : "mb-3 border-border bg-muted/50 shadow-xs"
      }
    >
      <CardContent className="space-y-2 p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 flex-1 items-start gap-2">
            {isBusy ? (
              <Loader2 className="mt-0.5 size-4 shrink-0 animate-spin text-foreground" />
            ) : isAuth ? (
              <KeyRound className="mt-0.5 size-4 shrink-0 text-amber-500" />
            ) : (
              <AlertTriangle className="mt-0.5 size-4 shrink-0 text-destructive" />
            )}
            <div className="min-w-0 flex-1 space-y-0.5">
              <p className="truncate text-xs font-semibold text-foreground" title={task.label}>
                {isBusy ? `正在投屏：${task.label}` : task.label}
              </p>
              <p
                className={
                  task.status === "error"
                    ? "text-[11px] leading-snug text-destructive"
                    : "text-[11px] leading-snug text-muted-foreground"
                }
              >
                {task.error || task.stage}
              </p>
            </div>
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-1.5">
            {isBusy ? (
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-7 px-2.5 text-xs"
                onClick={() => void onCancel()}
              >
                <Square className="size-3 fill-current" />
                取消
              </Button>
            ) : isAuth ? (
              <>
                {windowOpen ? (
                  <Button
                    type="button"
                    size="sm"
                    className="h-7 px-2.5 text-xs"
                    disabled={authBusy}
                    onClick={() => void onCompleteAuthAndRetry()}
                  >
                    {authBusy ? (
                      <Loader2 className="size-3 animate-spin" />
                    ) : (
                      <RefreshCw className="size-3" />
                    )}
                    我已登录，重试
                  </Button>
                ) : (
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    className="h-7 border border-border px-2.5 text-xs"
                    disabled={authBusy}
                    onClick={() => void onOpenAuth(task.sourceUrl)}
                  >
                    {authBusy ? (
                      <Loader2 className="size-3 animate-spin" />
                    ) : (
                      <KeyRound className="size-3" />
                    )}
                    电脑端登录
                  </Button>
                )}
                <Button
                  type="button"
                  size="icon-sm"
                  variant="ghost"
                  className="size-7"
                  onClick={onDismiss}
                  aria-label="关闭提示"
                >
                  <X className="size-3.5" />
                </Button>
              </>
            ) : (
              <>
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  className="h-7 px-2.5 text-xs"
                  onClick={() => void onRetry()}
                >
                  <RefreshCw className="size-3" />
                  重试
                </Button>
                {task.sniffJobId ? (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="h-7 px-2.5 text-xs"
                    onClick={onOpenSniffWorkspace}
                  >
                    <ExternalLink className="size-3" />
                    去解析页
                  </Button>
                ) : null}
                <Button
                  type="button"
                  size="icon-sm"
                  variant="ghost"
                  className="size-7"
                  onClick={onDismiss}
                  aria-label="关闭提示"
                >
                  <X className="size-3.5" />
                </Button>
              </>
            )}
          </div>
        </div>

        {isBusy ? (
          <div className="h-1 w-full overflow-hidden rounded-full bg-border">
            <div className="h-full w-2/3 animate-pulse rounded-full bg-foreground/75" />
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
