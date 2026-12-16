import { useState } from "react";
import type { BrowserAuthStatus, PlaybackStatus, SniffJobSnapshot } from "@sniffcast/shared";
import {
  AlertTriangle,
  ArrowUp,
  Globe,
  KeyRound,
  Link2,
  Loader2,
  RefreshCw,
  Square,
  X,
} from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent } from "@sniffcast/ui/card";
import { Input } from "@sniffcast/ui/input";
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
  onStartSniff: (url: string, forceBrowser?: boolean) => Promise<unknown>;
  onCancelSniff: () => Promise<void>;
  onClearJob: () => void;
  onFocusCommandInput?: () => void;
  onRequireTorrServer?: (label: string, onReady: () => void) => void;
  onOpenAuth: (url?: string) => Promise<void>;
  onCompleteAuth: (retryUrl?: string) => Promise<void>;
  onRequireDevice: () => void;
  onCastSuccess: (status: PlaybackStatus) => void;
  onOpenRemote: () => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function SniffWorkspace({
  job,
  submitting,
  authStatus,
  authBusy,
  status,
  hasSelectedDevice,
  torrserverReady,
  preferredTitle,
  preferredPoster,
  onStartSniff,
  onCancelSniff,
  onClearJob,
  onFocusCommandInput,
  onRequireTorrServer,
  onOpenAuth,
  onCompleteAuth,
  onRequireDevice,
  onCastSuccess,
  onOpenRemote,
  onToast,
}: SniffWorkspaceProps) {
  const [customTitle, setCustomTitle] = useState("");
  const [showTitleInput, setShowTitleInput] = useState(false);

  const running = isSniffJobActive(job?.status);
  const media = job?.media ?? [];
  const magnets = job?.magnets ?? [];
  const hasAnyResource = Boolean(job?.youtube || media.length > 0 || magnets.length > 0);
  const effectiveTitle = customTitle.trim() || preferredTitle || "";
  const targetUrlForAuth = job?.url || undefined;

  return (
    <div className="flex flex-col gap-3">
      {!job ? (
        <Card className="mx-auto w-full max-w-2xl border-dashed border-border bg-card shadow-2xs">
          <CardContent className="flex flex-col gap-3 p-5 sm:p-6">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-start gap-2.5">
                <div className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-muted text-foreground">
                  <Link2 className="size-4" />
                </div>
                <div className="space-y-1">
                  <h2 className="text-sm font-semibold text-foreground">
                    在顶部命令栏粘贴链接即可开始解析
                  </h2>
                  <p className="text-xs leading-relaxed text-muted-foreground">
                    支持普通视频网页自动嗅探（.m3u8 / .mp4）、YouTube 多画质直投以及磁力链接在线播，粘贴提交后会自动展示可投屏片源。
                  </p>
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
              <div className="flex flex-wrap items-center gap-1.5">
                <Badge variant="secondary" className="text-[11px]">
                  网页视频
                </Badge>
                <Badge variant="secondary" className="text-[11px]">
                  YouTube
                </Badge>
                <Badge variant="secondary" className="text-[11px]">
                  magnet 磁力
                </Badge>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setShowTitleInput((prev) => !prev)}
                  className="cursor-pointer text-xs text-muted-foreground transition-colors hover:text-foreground"
                >
                  {showTitleInput ? "收起标题" : "+ 自定义标题"}
                </button>
                {onFocusCommandInput ? (
                  <Button
                    type="button"
                    size="sm"
                    className="h-8 gap-1.5 text-xs"
                    disabled={submitting}
                    onClick={onFocusCommandInput}
                  >
                    <ArrowUp className="size-3.5" />
                    去顶部粘贴链接
                  </Button>
                ) : null}
              </div>
            </div>

            {showTitleInput ? (
              <Input
                type="text"
                value={customTitle}
                onChange={(e) => setCustomTitle(e.target.value)}
                placeholder="自定义投屏标题（可选，默认使用页面/视频标题）"
                className="h-8 text-xs"
                aria-label="自定义投屏标题"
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
                  type="button"
                  size="sm"
                  variant="destructive"
                  className="h-7 px-2.5 text-xs"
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
            <Button
              type="button"
              size="sm"
              className="shrink-0"
              disabled={authBusy}
              onClick={() => void onCompleteAuth(targetUrlForAuth)}
            >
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
            <Button
              type="button"
              size="sm"
              variant="secondary"
              className="shrink-0 border border-border"
              disabled={authBusy}
              onClick={() => void onOpenAuth(job.url)}
            >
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
            {!authStatus?.window_open ? (
              <div className="flex flex-wrap items-center gap-2 pt-0.5">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={authBusy}
                  onClick={() => void onOpenAuth(job.url)}
                >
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
          <div className="flex items-center justify-between gap-2 px-0.5 text-xs">
            <div className="flex min-w-0 items-center gap-2">
              {!running ? (
                <Button type="button" variant="ghost" size="sm" className="h-7 shrink-0 px-2 text-xs text-muted-foreground hover:text-foreground" onClick={onClearJob}>
                  <X className="size-3.5" />
                  清除结果
                </Button>
              ) : null}
              {job.page_title && !job.youtube ? (
                <span className="truncate font-medium text-foreground" title={job.page_title}>
                  {job.page_title}
                </span>
              ) : null}
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <button
                type="button"
                onClick={() => setShowTitleInput((prev) => !prev)}
                className="cursor-pointer text-[11px] text-muted-foreground transition-colors hover:text-foreground"
              >
                {showTitleInput ? "收起标题" : "+ 自定义标题"}
              </button>
              <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
                {getSniffInputKindLabel(job.input_kind)}
              </Badge>
            </div>
          </div>

          {showTitleInput ? (
            <Input
              type="text"
              value={customTitle}
              onChange={(e) => setCustomTitle(e.target.value)}
              placeholder="自定义投屏标题（可选，默认使用页面/视频标题）"
              className="h-8 text-xs"
              aria-label="自定义投屏标题"
            />
          ) : null}

          {job.youtube ? (
            <SniffYouTubeCard
              youtube={job.youtube}
              customTitle={effectiveTitle}
              customPoster={preferredPoster}
              status={status}
              hasSelectedDevice={hasSelectedDevice}
              onRequireDevice={onRequireDevice}
              onCastSuccess={onCastSuccess}
              onOpenRemote={onOpenRemote}
              onToast={onToast}
            />
          ) : null}

          <SniffMediaSection
            jobId={job.job_id}
            media={media}
            videoSummary={job.video_summary}
            customTitle={effectiveTitle}
            customPoster={preferredPoster}
            status={status}
            hasSelectedDevice={hasSelectedDevice}
            onRequireDevice={onRequireDevice}
            onCastSuccess={onCastSuccess}
            onOpenRemote={onOpenRemote}
            onToast={onToast}
          />

          <SniffMagnetSection
            magnets={magnets}
            customTitle={effectiveTitle}
            customPoster={preferredPoster}
            hasSelectedDevice={hasSelectedDevice}
            torrserverReady={torrserverReady}
            onRequireTorrServer={onRequireTorrServer}
            onRequireDevice={onRequireDevice}
            onCastSuccess={onCastSuccess}
            onToast={onToast}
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
                  <Button type="button" size="sm" variant="outline" disabled={authBusy} onClick={() => void onOpenAuth(job.url)}>
                    <KeyRound className="size-3.5" />
                    遇到需要登录的网页？在电脑打开登录窗口
                  </Button>
                  <Button type="button" size="sm" variant="secondary" disabled={submitting} onClick={() => void onStartSniff(job.url, true)}>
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
