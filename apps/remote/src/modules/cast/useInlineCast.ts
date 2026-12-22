import { useCallback, useEffect, useRef, useState } from "react";
import type {
  CatalogCard,
  CatalogEpisodeItem,
  CatalogYouTubeItem,
  PlaybackStatus,
  SniffJobSnapshot,
  YouTubeQuality,
} from "@sniffcast/shared";
import { remoteApi } from "@/modules/hooks/client";
import {
  isSniffJobActive,
  resolveSelectedVariantValue,
  resolveVariantUrlForCast,
} from "@/modules/sniff/helpers";

export interface InlineCastTask {
  kind: "youtube" | "episode" | "online";
  targetKey: string;
  label: string;
  posterUrl?: string;
  sourceUrl: string;
  stage: string;
  status: "running" | "casting" | "error" | "auth_required";
  error?: string;
  sniffJobId?: string;
}

interface PendingSniffCast {
  seq: number;
  jobId: string;
  kind: "episode" | "online";
  targetKey: string;
  title: string;
  posterUrl: string;
  sourceUrl: string;
  dispatched: boolean;
  startPosition?: number;
  onCastComplete?: (nextStatus: PlaybackStatus) => void;
}

type RetryAction = () => Promise<void>;

interface UseInlineCastOptions {
  activeJob: SniffJobSnapshot | null;
  hasSelectedDevice: boolean;
  startSniff: (url: string, forceBrowser?: boolean) => Promise<SniffJobSnapshot | null>;
  cancelSniff: () => Promise<void>;
  onRequireDevice: () => void;
  onCastSuccess: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

const AUTH_ERROR_RE =
  /登录|cookie|sign\s*in|not\s+a\s+bot|bot\s+check|verify\s+you/i;

export function isLikelyAuthError(message: string): boolean {
  return AUTH_ERROR_RE.test(message);
}

export function useInlineCast({
  activeJob,
  hasSelectedDevice,
  startSniff,
  cancelSniff,
  onRequireDevice,
  onCastSuccess,
  onToast,
}: UseInlineCastOptions) {
  const [task, setTask] = useState<InlineCastTask | null>(null);
  const seqRef = useRef(0);
  const pendingSniffRef = useRef<PendingSniffCast | null>(null);
  const lastRetryRef = useRef<RetryAction | null>(null);

  const dismissTask = useCallback(() => {
    seqRef.current += 1;
    pendingSniffRef.current = null;
    setTask(null);
  }, []);
  const dismissIfStale = useCallback(() => {
    setTask((prev) => (prev && (prev.status === "error" || prev.status === "auth_required") ? null : prev));
  }, []);

  const cancelTask = useCallback(async () => {
    const hadSniff = Boolean(pendingSniffRef.current);
    seqRef.current += 1;
    pendingSniffRef.current = null;
    setTask(null);
    if (hadSniff) {
      await cancelSniff();
    }
  }, [cancelSniff]);

  const castYouTubeDirect = useCallback(
    async (
      item: CatalogYouTubeItem,
      options?: { quality?: YouTubeQuality; sponsorblock?: boolean }
    ) => {
      if (!hasSelectedDevice) {
        onRequireDevice();
        return;
      }
      if (pendingSniffRef.current) {
        pendingSniffRef.current = null;
        void cancelSniff();
      }
      const seq = ++seqRef.current;
      const quality = options?.quality ?? "best";
      const sponsorblock = options?.sponsorblock ?? true;
      lastRetryRef.current = () => castYouTubeDirect(item, { quality, sponsorblock });

      setTask({
        kind: "youtube",
        targetKey: item.id || item.url,
        label: item.title,
        posterUrl: item.thumbnail_url || undefined,
        sourceUrl: item.url,
        stage: "正在解析 YouTube 并推送至投屏设备...",
        status: "casting",
      });

      try {
        const next = await remoteApi.castYouTube({
          url: item.url,
          title: item.title,
          poster_url: item.thumbnail_url || undefined,
          quality,
          sponsorblock,
        });
        if (seqRef.current !== seq) return;
        setTask(null);
        onCastSuccess(next);
        onToast(`已推送至投屏设备：${item.title}`);
      } catch (err) {
        if (seqRef.current !== seq) return;
        const msg = err instanceof Error ? err.message : String(err);
        const authNeeded = isLikelyAuthError(msg);
        setTask({
          kind: "youtube",
          targetKey: item.id || item.url,
          label: item.title,
          posterUrl: item.thumbnail_url || undefined,
          sourceUrl: item.url,
          stage: authNeeded ? "需要 YouTube 登录态" : "投屏失败",
          status: authNeeded ? "auth_required" : "error",
          error: msg,
        });
      }
    },
    [cancelSniff, hasSelectedDevice, onCastSuccess, onRequireDevice, onToast]
  );

  const startAutoSniffCast = useCallback(
    async (params: {
      kind: "episode" | "online";
      targetKey: string;
      url: string;
      title: string;
      posterUrl?: string;
      startPosition?: number;
      onCastComplete?: (nextStatus: PlaybackStatus) => void;
    }) => {
      if (!hasSelectedDevice) {
        onRequireDevice();
        return;
      }
      const seq = ++seqRef.current;
      pendingSniffRef.current = null;
      lastRetryRef.current = () => startAutoSniffCast(params);

      setTask({
        kind: params.kind,
        targetKey: params.targetKey,
        label: params.title,
        posterUrl: params.posterUrl,
        sourceUrl: params.url,
        stage: "正在后台解析播放地址...",
        status: "running",
      });

      const snap = await startSniff(params.url);
      if (seqRef.current !== seq) return;
      if (!snap) {
        setTask({
          kind: params.kind,
          targetKey: params.targetKey,
          label: params.title,
          posterUrl: params.posterUrl,
          sourceUrl: params.url,
          stage: "创建解析任务失败",
          status: "error",
          error: "无法启动解析任务，请检查网关连接后重试",
        });
        return;
      }

      pendingSniffRef.current = {
        seq,
        jobId: snap.job_id,
        kind: params.kind,
        targetKey: params.targetKey,
        title: params.title,
        posterUrl: params.posterUrl || "",
        sourceUrl: params.url,
        dispatched: false,
        startPosition: params.startPosition,
        onCastComplete: params.onCastComplete,
      };
      setTask((prev) =>
        prev
          ? {
              ...prev,
              sniffJobId: snap.job_id,
              stage: snap.stage || "正在后台解析播放地址...",
            }
          : prev
      );
    },
    [hasSelectedDevice, onRequireDevice, startSniff]
  );

  const castOnlineCard = useCallback(
    (card: CatalogCard, onCastComplete?: (nextStatus: PlaybackStatus) => void, startPosition?: number) => {
      void startAutoSniffCast({
        kind: "online", targetKey: card.detail_url, url: card.detail_url,
        title: card.title, posterUrl: card.poster_url || undefined, startPosition, onCastComplete,
      });
    },
    [startAutoSniffCast]
  );

  const castEpisode = useCallback(
    (
      ep: CatalogEpisodeItem,
      seriesTitle: string,
      posterUrl: string,
      onCastComplete?: (nextStatus: PlaybackStatus) => void
    ) => {
      const label = seriesTitle ? `${seriesTitle} · ${ep.label}` : ep.label;
      void startAutoSniffCast({
        kind: "episode",
        targetKey: ep.url,
        url: ep.url,
        title: label,
        posterUrl: posterUrl || undefined,
        onCastComplete,
      });
    },
    [startAutoSniffCast]
  );

  useEffect(() => {
    const pending = pendingSniffRef.current;
    if (!pending || !activeJob || activeJob.job_id !== pending.jobId) return;
    if (seqRef.current !== pending.seq) return;

    if (isSniffJobActive(activeJob.status)) {
      setTask((prev) =>
        prev && prev.sniffJobId === activeJob.job_id
          ? { ...prev, stage: activeJob.stage || "正在后台扫描视频流..." }
          : prev
      );
      return;
    }

    if (activeJob.status === "cancelled") {
      pendingSniffRef.current = null;
      setTask(null);
      return;
    }

    if (activeJob.status === "auth_required") {
      pendingSniffRef.current = null;
      setTask({
        kind: pending.kind,
        targetKey: pending.targetKey,
        label: pending.title,
        posterUrl: pending.posterUrl || undefined,
        sourceUrl: pending.sourceUrl,
        sniffJobId: activeJob.job_id,
        stage: "该页面需要登录后才能播放",
        status: "auth_required",
        error: activeJob.auth_hint || "请在电脑端完成登录后重试。",
      });
      return;
    }

    if (activeJob.status === "failed") {
      pendingSniffRef.current = null;
      const authNeeded = Boolean(activeJob.auth_suspected);
      setTask({
        kind: pending.kind,
        targetKey: pending.targetKey,
        label: pending.title,
        posterUrl: pending.posterUrl || undefined,
        sourceUrl: pending.sourceUrl,
        sniffJobId: activeJob.job_id,
        stage: authNeeded ? "可能需要网站登录" : "解析失败",
        status: authNeeded ? "auth_required" : "error",
        error: activeJob.error || "解析视频流失败，请重试或前往解析页排查",
      });
      return;
    }

    if (activeJob.status === "completed") {
      if (pending.dispatched) return;
      const best = activeJob.media?.[0];
      if (!best) {
        pendingSniffRef.current = null;
        const authNeeded = Boolean(activeJob.auth_suspected);
        setTask({
          kind: pending.kind,
          targetKey: pending.targetKey,
          label: pending.title,
          posterUrl: pending.posterUrl || undefined,
          sourceUrl: pending.sourceUrl,
          sniffJobId: activeJob.job_id,
          stage: authNeeded ? "可能需要网站登录" : "未发现可投屏视频流",
          status: authNeeded ? "auth_required" : "error",
          error:
            activeJob.auth_hint ||
            "该页面未捕获到有效视频流，可前往解析页手动重嗅探。",
        });
        return;
      }

      pending.dispatched = true;
      const selectedVariant = resolveSelectedVariantValue(best);
      const variantUrl = resolveVariantUrlForCast(best, selectedVariant);
      setTask({
        kind: pending.kind,
        targetKey: pending.targetKey,
        label: pending.title,
        posterUrl: pending.posterUrl || undefined,
        sourceUrl: pending.sourceUrl,
        sniffJobId: activeJob.job_id,
        stage: "已捕获视频流，正在推送至投屏设备...",
        status: "casting",
      });

      void remoteApi
        .castSniffMedia({
          job_id: activeJob.job_id,
          media_id: best.id,
          ...(variantUrl ? { variant_url: variantUrl } : {}),
          title: pending.title || best.title,
          poster_url:
            pending.posterUrl || activeJob.video_summary?.posterUrl || undefined,
          ...(pending.startPosition && pending.startPosition > 0
            ? { start_position: pending.startPosition }
            : {}),
        })
        .then((nextStatus) => {
          if (seqRef.current !== pending.seq) return;
          pendingSniffRef.current = null;
          setTask(null);
          pending.onCastComplete?.(nextStatus);
          onCastSuccess(nextStatus);
          onToast(`已推送至投屏设备：${pending.title}`);
        })
        .catch((err) => {
          if (seqRef.current !== pending.seq) return;
          pendingSniffRef.current = null;
          setTask({
            kind: pending.kind,
            targetKey: pending.targetKey,
            label: pending.title,
            posterUrl: pending.posterUrl || undefined,
            sourceUrl: pending.sourceUrl,
            sniffJobId: activeJob.job_id,
            stage: "推送投屏失败",
            status: "error",
            error: err instanceof Error ? err.message : String(err),
          });
        });
    }
  }, [activeJob, onCastSuccess, onToast]);

  const retryTask = useCallback(async () => {
    const action = lastRetryRef.current;
    if (action) await action();
  }, []);

  const activeTargetKey =
    task && (task.status === "running" || task.status === "casting") ? task.targetKey : null;

  return { task, activeTargetKey, castYouTubeDirect, castOnlineCard, castEpisode, cancelTask, dismissTask, dismissIfStale, retryTask };
}
