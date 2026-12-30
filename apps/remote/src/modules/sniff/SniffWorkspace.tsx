import { useState } from "react";
import type { BrowserAuthStatus, PlaybackStatus, SniffJobSnapshot } from "@sniffcast/shared";
import {
  AlertTriangle, ArrowLeft, ArrowUp, ClipboardPaste, Globe,
  KeyRound, Link2, Loader2, RefreshCw, Square, X,
} from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent } from "@sniffcast/ui/card";
import { Input } from "@sniffcast/ui/input";
import { cn } from "@sniffcast/ui/utils";
import { classifySmartInput, normalizeDirectInput } from "@/modules/catalog/helpers";
import type { RequireDeviceFn } from "@/modules/devices/helpers";
import { canReadClipboard, parseLaunchIntent, readClipboardText } from "@/modules/pwa/helpers";
import { useViewport } from "@/modules/viewport/useViewport";
import { getSniffInputKindLabel, isSniffJobActive } from "./helpers";
import { SniffMagnetSection } from "./SniffMagnetSection";
import { SniffMediaSection } from "./SniffMediaSection";
import { SniffYouTubeCard } from "./SniffYouTubeCard";

interface SniffWorkspaceProps {
  job: SniffJobSnapshot | null;
  submitting: boolean;
  authStatus: BrowserAuthStatus | null;
  authBusy: boolean;
  status: PlaybackStatus | null;
  hasSelectedDevice: boolean;
  torrserverReady?: boolean;
  preferredTitle?: string;
  preferredPoster?: string;
  canGoBack?: boolean;
  backLabel?: string;
  onBack?: () => void;
  onStartSniff: (url: string, forceBrowser?: boolean) => Promise<unknown>;
  onCancelSniff: () => Promise<void>;
  onClearJob: () => void;
  onFocusCommandInput?: () => void;
  onRequireTorrServer?: (label: string, onReady: () => void) => void;
  onOpenAuth: (url?: string) => Promise<void>;
  onCompleteAuth: (retryUrl?: string) => Promise<void>;
  onRequireDevice: RequireDeviceFn;
  onCastSuccess: (status: PlaybackStatus) => void;
  onOpenRemote: () => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function SniffWorkspace(props: SniffWorkspaceProps) {
  const {
    job, submitting, authStatus, authBusy, status, hasSelectedDevice, torrserverReady,
    preferredTitle, preferredPoster, canGoBack, backLabel, onBack, onStartSniff,
    onCancelSniff, onClearJob, onFocusCommandInput, onRequireTorrServer,
    onOpenAuth, onCompleteAuth, onRequireDevice, onCastSuccess, onOpenRemote, onToast,
  } = props;
  const { isDesktop } = useViewport();
  const isTouch = !isDesktop;
  const [customTitle, setCustomTitle] = useState("");
  const [showTitleInput, setShowTitleInput] = useState(false);
  const [pasting, setPasting] = useState(false);
  const clipboardSupported = canReadClipboard();

  const running = isSniffJobActive(job?.status);
  const media = job?.media ?? [];
  const magnets = job?.magnets ?? [];
  const hasAnyResource = Boolean(job?.youtube || media.length > 0 || magnets.length > 0);
  const effectiveTitle = customTitle.trim() || preferredTitle || "";
  const displayTitle = effectiveTitle || job?.page_title || "";
  const targetUrlForAuth = job?.url || undefined;
  const authBannerShown = Boolean(
    authStatus?.window_open || job?.auth_suspected || job?.status === "auth_required"
  );
  const titleToggleClass = cn(
    "inline-flex cursor-pointer items-center rounded-md px-2 text-muted-foreground transition-colors hover:text-foreground",
    isTouch ? "min-h-9 text-xs" : "min-h-7 text-[11px]"
  );

  const handlePasteAndSniff = async () => {
    if (pasting || submitting) return;
    setPasting(true);
    try {
      const text = (await readClipboardText()).trim();
      if (!text) {
        onToast("剪贴板为空或未授权读取，请手动粘贴链接", true);
        onFocusCommandInput?.();
        return;
      }
      const targetUrl =
        classifySmartInput(text) === "url"
          ? normalizeDirectInput(text)
          : parseLaunchIntent(`?text=${encodeURIComponent(text)}`).sniffUrl;
      if (!targetUrl) {
        onToast("未在剪贴板检测到有效链接，请手动输入或粘贴", true);
        onFocusCommandInput?.();
        return;
      }
      await onStartSniff(targetUrl);
    } finally {
      setPasting(false);
    }
  };

  return (
    <div className="flex flex-col gap-3">
      {canGoBack && onBack ? (
        <div className="flex items-center justify-between gap-2">
          <Button
            type="button" variant="ghost" size="sm" onClick={onBack}
            className={cn("text-xs", isTouch ? "h-9 px-2.5" : "h-7 px-2")}
          >
            <ArrowLeft className="size-3.5" />
            {backLabel || "返回上一页"}
          </Button>
        </div>
      ) : null}
      {!job && submitting ? (
        <Card className="border-border bg-muted/40">
          <CardContent className="space-y-2.5 p-4">
            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="inline-flex min-w-0 items-center gap-2 font-medium text-foreground">
                <Loader2 className="size-4 shrink-0 animate-spin text-foreground" />
                <span className="truncate">{preferredTitle || "正在提交解析任务..."}</span>
              </span>
              <Badge variant="outline" className="shrink-0 px-1.5 py-0 text-[10px]">
                解析中
              </Badge>
            </div>
            <p className="text-[11px] text-muted-foreground">
              {preferredTitle ? "正在解析视频信息与可用画质，请稍候..." : "正在提交链接并提取可用资源，请稍候..."}
            </p>
            <div className="h-1 w-full overflow-hidden rounded-full bg-border">
              <div className="h-full w-2/3 animate-pulse rounded-full bg-foreground/70" />
            </div>
          </CardContent>
        </Card>
      ) : !job ? (
        <Card className="mx-auto w-full max-w-2xl border-dashed border-border bg-card shadow-2xs">
          <CardContent className="flex flex-col gap-3.5 p-5 sm:p-6">
            <div className="flex items-start gap-2.5">
              <div className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-muted text-foreground">
                <Link2 className="size-4" />
              </div>
              <div className="space-y-1">
                <h2 className="text-sm font-semibold text-foreground">
                  粘贴视频链接，一键投屏到电视
                </h2>
                <p className="text-xs leading-relaxed text-muted-foreground">
                  支持网页视频、YouTube 和磁力链接，粘贴后自动识别可播放画质。
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <Badge variant="secondary" className="text-[11px]">网页视频</Badge>
              <Badge variant="secondary" className="text-[11px]">YouTube</Badge>
              <Badge variant="secondary" className="text-[11px]">磁力链接</Badge>
            </div>

            <div className={cn("flex flex-wrap items-center gap-2", isTouch ? "flex-col items-stretch sm:flex-row sm:items-center sm:justify-between" : "justify-between")}>
              <div className={cn("flex flex-wrap items-center gap-2", isTouch && "w-full sm:w-auto")}>
                {clipboardSupported ? (
                  <Button
                    type="button"
                    size="sm"
                    disabled={pasting || submitting}
                    onClick={() => void handlePasteAndSniff()}
                    className={cn("gap-1.5 text-xs", isTouch ? "h-10 flex-1 px-4 sm:flex-none" : "h-8 px-3")}
                  >
                    {pasting ? <Loader2 className="size-3.5 animate-spin" /> : <ClipboardPaste className="size-3.5" />}
                    粘贴链接并解析
                  </Button>
                ) : null}
                {onFocusCommandInput ? (
                  <Button
                    type="button"
                    size="sm"
                    variant={clipboardSupported ? "outline" : "default"}
                    onClick={onFocusCommandInput}
                    className={cn("gap-1.5 text-xs", isTouch ? "h-10 flex-1 px-4 sm:flex-none" : "h-8 px-3")}
                  >
                    <ArrowUp className="size-3.5" />
                    {clipboardSupported ? "手动输入链接" : "粘贴或输入链接"}
                  </Button>
                ) : null}
              </div>

              <button type="button" onClick={() => setShowTitleInput((prev) => !prev)} className={cn(titleToggleClass, isTouch && "self-start sm:self-auto")}>
                {showTitleInput ? "收起标题" : "+ 自定义标题"}
              </button>
            </div>

            {showTitleInput ? (
              <Input
                type="text" value={customTitle} onChange={(e) => setCustomTitle(e.target.value)}
                placeholder="自定义投屏标题（可选，默认使用页面标题）"
                className={cn(isTouch ? "h-10 text-sm" : "h-8 text-xs")} aria-label="自定义投屏标题"
              />
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      {running && job ? (
        <Card className="border-border bg-muted/40">
          <CardContent className="space-y-2 p-3.5">
            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="inline-flex min-w-0 items-center gap-1.5 font-medium text-foreground">
                <Loader2 className="size-3.5 shrink-0 animate-spin text-foreground" />
                <span className="truncate">{job.stage || "正在后台解析页面资源..."}</span>
              </span>
              <div className="flex shrink-0 items-center gap-2">
                <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
                  {getSniffInputKindLabel(job.input_kind)}
                </Badge>
                <Button
                  type="button" size="sm" variant="destructive"
                  className={cn("text-xs", isTouch ? "h-9 px-3" : "h-7 px-2.5")}
                  onClick={() => void onCancelSniff()}
                >
                  <Square className="size-3 fill-current" />
                  停止
                </Button>
              </div>
            </div>
            <div className="h-1 w-full overflow-hidden rounded-full bg-border">
              <div className="h-full w-2/3 animate-pulse rounded-full bg-foreground/70" />
            </div>
          </CardContent>
        </Card>
      ) : null}

      {authStatus?.window_open ? (
        <Card className="border-amber-500/40 bg-card">
          <CardContent className="flex flex-col gap-2.5 p-3.5 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex min-w-0 items-start gap-2.5">
              <KeyRound className="mt-0.5 size-4 shrink-0 text-amber-500" />
              <div className="min-w-0 space-y-0.5">
                <p className="text-xs font-semibold text-foreground">已在网关电脑弹出 Chrome 登录窗口</p>
                <p className="text-[11px] leading-snug text-muted-foreground">
                  请在电脑屏幕扫码或输入账号密码完成登录，再点击右侧按钮保存并重新解析。
                </p>
              </div>
            </div>
            <Button type="button" size="sm" className={cn("shrink-0", isTouch && "h-9")} disabled={authBusy} onClick={() => void onCompleteAuth(targetUrlForAuth)}>
              {authBusy ? <Loader2 className="size-3.5 animate-spin" /> : <RefreshCw className="size-3.5" />}
              我已登录，重新解析
            </Button>
          </CardContent>
        </Card>
      ) : job?.auth_suspected || job?.status === "auth_required" ? (
        <Card className="border-amber-500/35 bg-muted/40">
          <CardContent className="flex flex-col gap-2.5 p-3.5 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex min-w-0 items-start gap-2.5">
              <KeyRound className="mt-0.5 size-4 shrink-0 text-amber-500" />
              <div className="min-w-0 space-y-0.5">
                <p className="text-xs font-semibold text-foreground">该页面可能需要登录后才能访问媒体资源</p>
                <p className="text-[11px] leading-snug text-muted-foreground">
                  {job.auth_hint || "在网关电脑弹出独立 Chrome 完成登录，后续解析会自动复用登录态。"}
                </p>
              </div>
            </div>
            <Button type="button" size="sm" variant="secondary" className={cn("shrink-0 border border-border", isTouch && "h-9")} disabled={authBusy} onClick={() => void onOpenAuth(job.url)}>
              {authBusy ? <Loader2 className="size-3.5 animate-spin" /> : <KeyRound className="size-3.5" />}
              在电脑打开登录窗口
            </Button>
          </CardContent>
        </Card>
      ) : null}

      {job?.status === "failed" && job.error ? (
        <Card className="border-destructive/35 bg-destructive/5">
          <CardContent className="space-y-2 p-3.5">
            <div className="flex items-start gap-2 text-xs text-destructive">
              <AlertTriangle className="mt-0.5 size-4 shrink-0" />
              <span className="break-words">{job.error}</span>
            </div>
            {!authBannerShown ? (
              <div className="flex flex-wrap items-center gap-2 pt-0.5">
                <Button type="button" size="sm" variant="outline" className={cn(isTouch && "h-9")} disabled={authBusy} onClick={() => void onOpenAuth(job.url)}>
                  <KeyRound className="size-3.5" />
                  遇到需要登录的网页？在电脑打开登录窗口
                </Button>
              </div>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      {job ? (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 px-0.5 text-xs">
            <div className="flex min-w-0 items-center gap-2">
              {!running ? (
                <Button
                  type="button" variant="ghost" size="sm" onClick={onClearJob}
                  className={cn("shrink-0 text-xs text-muted-foreground hover:text-foreground", isTouch ? "h-9 px-2.5" : "h-7 px-2")}
                >
                  <X className="size-3.5" />
                  清除结果
                </Button>
              ) : null}
              {displayTitle && !job.youtube ? (
                <span className="truncate font-medium text-foreground" title={displayTitle}>
                  {displayTitle}
                </span>
              ) : null}
            </div>
            <div className="flex shrink-0 items-center gap-1.5">
              <button type="button" onClick={() => setShowTitleInput((prev) => !prev)} className={titleToggleClass}>
                {showTitleInput ? "收起标题" : "+ 自定义标题"}
              </button>
              <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
                {getSniffInputKindLabel(job.input_kind)}
              </Badge>
            </div>
          </div>

          {showTitleInput ? (
            <Input
              type="text" value={customTitle} onChange={(e) => setCustomTitle(e.target.value)}
              placeholder="自定义投屏标题（可选，默认使用页面标题）"
              className={cn(isTouch ? "h-10 text-sm" : "h-8 text-xs")} aria-label="自定义投屏标题"
            />
          ) : null}

          {job.youtube ? (
            <SniffYouTubeCard
              youtube={job.youtube} customTitle={effectiveTitle} customPoster={preferredPoster}
              status={status} hasSelectedDevice={hasSelectedDevice} onRequireDevice={onRequireDevice}
              onCastSuccess={onCastSuccess} onOpenRemote={onOpenRemote} onToast={onToast}
            />
          ) : null}
          <SniffMediaSection
            jobId={job.job_id} media={media} videoSummary={job.video_summary}
            customTitle={effectiveTitle} customPoster={preferredPoster} status={status}
            hasSelectedDevice={hasSelectedDevice} onRequireDevice={onRequireDevice}
            onCastSuccess={onCastSuccess} onOpenRemote={onOpenRemote} onToast={onToast}
          />
          <SniffMagnetSection
            magnets={magnets} customTitle={effectiveTitle} customPoster={preferredPoster}
            hasSelectedDevice={hasSelectedDevice} torrserverReady={torrserverReady}
            onRequireTorrServer={onRequireTorrServer} onRequireDevice={onRequireDevice}
            onCastSuccess={onCastSuccess} onToast={onToast}
          />
          {!running && !hasAnyResource && job.status !== "failed" && !job.video_summary?.hasBlobVideo ? (
            <Card className="border-dashed border-border bg-card">
              <CardContent className="flex flex-col items-center gap-2.5 px-4 py-6 text-center">
                <Globe className="size-6 text-muted-foreground/60" />
                <div className="space-y-1">
                  <p className="text-xs font-medium text-foreground">
                    {job.status === "cancelled" ? "已取消本次页面解析" : "未在该页面发现可投屏的视频流或磁力链接"}
                  </p>
                  <p className="text-[11px] text-muted-foreground">
                    如果该网站需要登录，或页面需点击后才加载播放器，可尝试以下操作：
                  </p>
                </div>
                <div className="flex flex-wrap items-center justify-center gap-2 pt-1">
                  <Button type="button" size="sm" variant="outline" className={cn(isTouch && "h-9")} disabled={authBusy} onClick={() => void onOpenAuth(job.url)}>
                    <KeyRound className="size-3.5" />
                    遇到需要登录的网页？在电脑打开登录窗口
                  </Button>
                  <Button type="button" size="sm" variant="secondary" className={cn(isTouch && "h-9")} disabled={submitting} onClick={() => void onStartSniff(job.url, true)}>
                    <RefreshCw className="size-3.5" />
                    重新嗅探
                  </Button>
                </div>
              </CardContent>
            </Card>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
