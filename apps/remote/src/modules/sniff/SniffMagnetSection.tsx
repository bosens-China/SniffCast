import { useState } from "react";
import {
  formatBytes,
  type MagnetCandidate,
  type MagnetFileItem,
  type PlaybackStatus,
  type SubtitleMode,
} from "@sniffcast/shared";
import {
  ChevronDown,
  ChevronUp,
  FileVideo,
  Loader2,
  Magnet,
  Subtitles,
  Zap,
} from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent } from "@sniffcast/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@sniffcast/ui/select";
import type { RequireDeviceFn } from "@/modules/devices/helpers";
import { remoteApi } from "@/modules/hooks/client";

interface SniffMagnetSectionProps {
  magnets: MagnetCandidate[];
  customTitle: string;
  customPoster?: string;
  hasSelectedDevice: boolean;
  torrserverReady?: boolean;
  onRequireTorrServer?: (label: string, onReady: () => void) => void;
  onRequireDevice: RequireDeviceFn;
  onCastSuccess: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function SniffMagnetSection({
  magnets,
  customTitle,
  customPoster,
  hasSelectedDevice,
  torrserverReady = true,
  onRequireTorrServer,
  onRequireDevice,
  onCastSuccess,
  onToast,
}: SniffMagnetSectionProps) {
  const [subtitleMode, setSubtitleMode] = useState<SubtitleMode>("auto");
  const [expandedHash, setExpandedHash] = useState<string | null>(null);
  const [filesByHash, setFilesByHash] = useState<
    Record<string, MagnetFileItem[]>
  >({});
  const [inspectingHash, setInspectingHash] = useState<string | null>(null);
  const [castingKey, setCastingKey] = useState<string | null>(null);

  if (magnets.length === 0) return null;

  const runToggleFiles = async (m: MagnetCandidate) => {
    setExpandedHash(m.infoHash);
    if (filesByHash[m.infoHash] || m.files?.length) return;
    setInspectingHash(m.infoHash);
    try {
      const res = await remoteApi.inspectMagnet(m.magnetUri);
      setFilesByHash((prev) => ({
        ...prev,
        [m.infoHash]: res.files ?? [],
      }));
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setInspectingHash((prev) => (prev === m.infoHash ? null : prev));
    }
  };

  const toggleFiles = async (m: MagnetCandidate) => {
    if (expandedHash === m.infoHash) {
      setExpandedHash(null);
      return;
    }
    if (!torrserverReady && onRequireTorrServer) {
      onRequireTorrServer(customTitle.trim() || m.displayName, () => {
        void runToggleFiles(m);
      });
      return;
    }
    await runToggleFiles(m);
  };

  const runCastMagnet = async (
    m: MagnetCandidate,
    title: string,
    fileIndex?: number,
    skipDeviceCheck = false
  ) => {
    if (!skipDeviceCheck && !hasSelectedDevice) {
      onRequireDevice(
        () => { void runCastMagnet(m, title, fileIndex, true); },
        customTitle.trim() || title
      );
      return;
    }
    const key = `${m.infoHash}_${fileIndex ?? "main"}`;
    setCastingKey(key);
    try {
      const next = await remoteApi.castMagnet({
        magnet_uri: m.magnetUri,
        title: customTitle.trim() || title,
        poster_url: customPoster || undefined,
        subtitle_mode: subtitleMode,
        ...(fileIndex !== undefined ? { file_index: fileIndex } : {}),
      });
      onCastSuccess(next);
      onToast(`正在推送磁力播放：${title}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setCastingKey(null);
    }
  };

  const handleCastMagnet = async (
    m: MagnetCandidate,
    title: string,
    fileIndex?: number
  ) => {
    if (!torrserverReady && onRequireTorrServer) {
      onRequireTorrServer(customTitle.trim() || title, () => {
        void runCastMagnet(m, title, fileIndex);
      });
      return;
    }
    await runCastMagnet(m, title, fileIndex);
  };

  return (
    <section className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2 px-0.5">
        <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-foreground">
          <Magnet className="size-3.5 text-muted-foreground" />
          磁力资源 ({magnets.length})
        </span>
        <div className="flex items-center gap-1.5">
          <Subtitles className="size-3.5 text-muted-foreground" />
          <div className="w-[162px]">
            <Select
              value={subtitleMode}
              onValueChange={(v) => setSubtitleMode(v as SubtitleMode)}
            >
              <SelectTrigger className="h-7 text-[11px]" aria-label="磁力字幕策略">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="auto">自动（内嵌/软封）</SelectItem>
                <SelectItem value="embedded">仅保留内嵌字幕</SelectItem>
                <SelectItem value="external_soft">外挂无损封装 MKV</SelectItem>
                <SelectItem value="burn_in">硬字幕烧录（保底）</SelectItem>
                <SelectItem value="off">关闭字幕</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>
      </div>

      <div className="space-y-2">
        {magnets.map((m) => {
          const files = filesByHash[m.infoHash] || m.files || [];
          const isOpen = expandedHash === m.infoHash;
          const isInspecting = inspectingHash === m.infoHash;
          const mainKey = `${m.infoHash}_main`;
          const isCastingMain = castingKey === mainKey;

          return (
            <Card
              key={m.id}
              className="transition-colors hover:border-foreground/25"
            >
              <CardContent className="space-y-2 p-3">
                <div className="flex items-start justify-between gap-2.5">
                  <div className="min-w-0 flex-1 space-y-1">
                    <p
                      className="line-clamp-2 text-xs font-medium leading-snug text-foreground"
                      title={m.displayName}
                    >
                      {m.displayName}
                    </p>
                    <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
                      <Badge
                        variant="outline"
                        className="px-1.5 py-0 font-mono text-[10px]"
                      >
                        {m.infoHash.slice(0, 10)}
                      </Badge>
                      {m.sizeText ? <span>{m.sizeText}</span> : null}
                      {files.length > 1 ? (
                        <Badge
                          variant="secondary"
                          className="px-1.5 py-0 text-[10px]"
                        >
                          共 {files.length} 集
                        </Badge>
                      ) : null}
                    </div>
                  </div>

                  <div className="flex shrink-0 items-center gap-1.5">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => void toggleFiles(m)}
                    >
                      {isInspecting ? (
                        <Loader2 className="size-3 animate-spin" />
                      ) : isOpen ? (
                        <ChevronUp className="size-3.5" />
                      ) : (
                        <ChevronDown className="size-3.5" />
                      )}
                      选集
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      disabled={castingKey !== null}
                      onClick={() => void handleCastMagnet(m, m.displayName)}
                    >
                      {isCastingMain ? (
                        <Loader2 className="size-3.5 animate-spin" />
                      ) : (
                        <Zap className="size-3.5" />
                      )}
                      秒播
                    </Button>
                  </div>
                </div>

                {isOpen ? (
                  <div className="max-h-52 space-y-1.5 overflow-y-auto border-t border-border/70 pt-2">
                    {files.length === 0 ? (
                      <p className="py-2 text-center text-[11px] text-muted-foreground">
                        {isInspecting
                          ? "正在通过 TorrServer 解析种子文件列表..."
                          : "暂无多文件信息，可直接点「秒播」起播主视频"}
                      </p>
                    ) : (
                      files.map((f) => {
                        const epKey = `${m.infoHash}_${f.index}`;
                        const isCastingEp = castingKey === epKey;
                        return (
                          <div
                            key={f.index}
                            className="flex items-center justify-between gap-2 rounded-lg bg-muted/55 px-2.5 py-1.5"
                          >
                            <div className="flex min-w-0 items-center gap-2">
                              <FileVideo className="size-3.5 shrink-0 text-muted-foreground" />
                              <div className="min-w-0">
                                <p className="truncate text-xs font-medium text-foreground">
                                  {f.name}
                                </p>
                                <p className="text-[11px] text-muted-foreground tabular-nums">
                                  {formatBytes(f.sizeBytes)}
                                  {f.subtitles?.length
                                    ? ` · ${f.subtitles.length} 条字幕`
                                    : ""}
                                </p>
                              </div>
                            </div>
                            <Button
                              type="button"
                              size="sm"
                              variant="secondary"
                              className="h-7 shrink-0 px-2.5 text-xs"
                              disabled={castingKey !== null}
                              onClick={() =>
                                void handleCastMagnet(m, f.name, f.index)
                              }
                            >
                              {isCastingEp ? (
                                <Loader2 className="size-3 animate-spin" />
                              ) : null}
                              播放
                            </Button>
                          </div>
                        );
                      })
                    )}
                  </div>
                ) : null}
              </CardContent>
            </Card>
          );
        })}
      </div>
    </section>
  );
}
