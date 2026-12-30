import { Fragment, useState } from "react";
import {
  formatBytes,
  type CatalogMagnetItem,
  type MagnetFileItem,
  type PlaybackStatus,
  type SubtitleMode,
} from "@sniffcast/shared";
import {
  ChevronDown,
  ChevronUp,
  FileVideo,
  Loader2,
  Subtitles,
  Zap,
} from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@sniffcast/ui/select";
import { cn } from "@sniffcast/ui/utils";
import type { RequireDeviceFn } from "@/modules/devices/helpers";
import { remoteApi } from "@/modules/hooks/client";
import { useViewport } from "@/modules/viewport/useViewport";

const SUBTITLE_SHORT_LABELS: Record<SubtitleMode, string> = {
  auto: "自动",
  embedded: "内嵌",
  external_soft: "外挂",
  burn_in: "硬烧",
  off: "关闭",
};

/** Insert soft break opportunities after separators without splitting tokens like AAC/mkv or decimals like 2.2G / DDP5.1 / H.264. */
function renderBreakableText(text: string) {
  const nodes: Array<string | ReturnType<typeof Fragment>> = [];
  const sepRe = /[_\-/]+|\./g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = sepRe.exec(text)) !== null) {
    const sep = match[0];
    const start = match.index;
    const end = start + sep.length;
    const prev = start > 0 ? text[start - 1] : "";
    const next = end < text.length ? text[end] : "";
    const prevTwo = start > 1 ? text[start - 2] : "";
    const isDecimalDot = sep === "." && /\d/.test(prev) && /\d/.test(next);
    const isCodecDot =
      sep === "." &&
      /[hx]/i.test(prev) &&
      !/[a-z0-9]/i.test(prevTwo) &&
      /^26[45](?:\b|[^0-9])/.test(text.slice(end));
    nodes.push(text.slice(lastIndex, end));
    if (!isDecimalDot && !isCodecDot) {
      nodes.push(<wbr key={`wbr-${start}`} />);
    }
    lastIndex = end;
  }
  if (lastIndex === 0) return text;
  if (lastIndex < text.length) nodes.push(text.slice(lastIndex));
  return nodes;
}

interface InlineMagnetListProps {
  magnets: CatalogMagnetItem[];
  title: string;
  posterUrl: string;
  torrAvailable: boolean;
  hasSelectedDevice: boolean;
  onRequireTorrServer: (label: string, onReady: () => void) => void;
  onRequireDevice: RequireDeviceFn;
  onCastSuccess: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function InlineMagnetList({
  magnets,
  title,
  posterUrl,
  torrAvailable,
  hasSelectedDevice,
  onRequireTorrServer,
  onRequireDevice,
  onCastSuccess,
  onToast,
}: InlineMagnetListProps) {
  const { isDesktop } = useViewport();
  const isTouch = !isDesktop;
  const [subtitleMode, setSubtitleMode] = useState<SubtitleMode>("auto");
  const [showSubtitleOptions, setShowSubtitleOptions] = useState(false);
  const [expandedHash, setExpandedHash] = useState<string | null>(null);
  const [filesByHash, setFilesByHash] = useState<Record<string, MagnetFileItem[]>>({});
  const [inspectingHash, setInspectingHash] = useState<string | null>(null);
  const [castingKey, setCastingKey] = useState<string | null>(null);

  const runInspect = async (magnet: CatalogMagnetItem) => {
    setExpandedHash(magnet.info_hash);
    if (filesByHash[magnet.info_hash]) return;
    setInspectingHash(magnet.info_hash);
    try {
      const res = await remoteApi.inspectMagnet(magnet.uri);
      setFilesByHash((prev) => ({ ...prev, [magnet.info_hash]: res.files ?? [] }));
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setInspectingHash((prev) => (prev === magnet.info_hash ? null : prev));
    }
  };

  const handleToggleFiles = (magnet: CatalogMagnetItem) => {
    if (expandedHash === magnet.info_hash) {
      setExpandedHash(null);
      return;
    }
    if (!torrAvailable) {
      onRequireTorrServer(title || magnet.display_name, () => {
        void runInspect(magnet);
      });
      return;
    }
    void runInspect(magnet);
  };

  const runCast = async (
    magnet: CatalogMagnetItem,
    castTitle: string,
    fileIndex?: number,
    skipDeviceCheck = false
  ) => {
    if (!skipDeviceCheck && !hasSelectedDevice) {
      onRequireDevice(
        () => { void runCast(magnet, castTitle, fileIndex, true); },
        castTitle || title || magnet.display_name
      );
      return;
    }
    const key = `${magnet.info_hash}_${fileIndex ?? "main"}`;
    setCastingKey(key);
    try {
      const next = await remoteApi.castMagnet({
        magnet_uri: magnet.uri,
        title: castTitle || title || magnet.display_name,
        poster_url: posterUrl || undefined,
        subtitle_mode: subtitleMode,
        ...(fileIndex !== undefined ? { file_index: fileIndex } : {}),
      });
      onCastSuccess(next);
      onToast(`正在推送磁力播放：${castTitle || title}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setCastingKey(null);
    }
  };

  const handleCast = (
    magnet: CatalogMagnetItem,
    castTitle: string,
    fileIndex?: number
  ) => {
    if (!torrAvailable) {
      onRequireTorrServer(castTitle || magnet.display_name, () => {
        void runCast(magnet, castTitle, fileIndex);
      });
      return;
    }
    void runCast(magnet, castTitle, fileIndex);
  };

  const subtitleExpanded = !isTouch || showSubtitleOptions;

  return (
    <div className="space-y-2">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-end">
        {isTouch ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-9 self-end px-2.5 text-xs text-muted-foreground hover:text-foreground"
            onClick={() => setShowSubtitleOptions((prev) => !prev)}
            aria-expanded={showSubtitleOptions}
          >
            <Subtitles className="size-3.5" />
            <span>
              字幕选项
              {subtitleMode !== "auto" ? ` · ${SUBTITLE_SHORT_LABELS[subtitleMode]}` : ""}
            </span>
            {showSubtitleOptions ? (
              <ChevronUp className="size-3.5" />
            ) : (
              <ChevronDown className="size-3.5" />
            )}
          </Button>
        ) : null}

        {subtitleExpanded ? (
          <div className="flex items-center justify-end gap-1.5">
            {!isTouch ? <Subtitles className="size-3.5 text-muted-foreground" /> : null}
            <div className={cn(isTouch ? "w-full sm:w-[210px]" : "w-[164px]")}>
              <Select
                value={subtitleMode}
                onValueChange={(v) => setSubtitleMode(v as SubtitleMode)}
              >
                <SelectTrigger
                  className={cn(isTouch ? "h-9 text-xs" : "h-7 text-[11px]")}
                  aria-label="磁力字幕策略"
                >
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
        ) : null}
      </div>

      {magnets.map((magnet) => {
        const isOpen = expandedHash === magnet.info_hash;
        const isInspecting = inspectingHash === magnet.info_hash;
        const files = filesByHash[magnet.info_hash] ?? [];
        const mainKey = `${magnet.info_hash}_main`;
        const isCastingMain = castingKey === mainKey;

        return (
          <div
            key={magnet.info_hash}
            className="space-y-2 rounded-xl border border-border/70 bg-muted/25 px-3 py-2.5 lg:py-2"
          >
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0 flex-1 space-y-0.5">
                <p className="line-clamp-2 break-words text-xs leading-snug font-medium text-foreground">
                  {renderBreakableText(magnet.display_name)}
                </p>
                {magnet.size_label ? (
                  <span className="inline-block text-[10px] text-muted-foreground">
                    体积 {magnet.size_label}
                  </span>
                ) : null}
              </div>
              <div className="flex shrink-0 items-center gap-1.5">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="h-9 flex-1 px-3 text-xs sm:flex-none lg:h-7 lg:px-2"
                  onClick={() => handleToggleFiles(magnet)}
                >
                  {isInspecting ? (
                    <Loader2 className="size-3 animate-spin" />
                  ) : isOpen ? (
                    <ChevronUp className="size-3" />
                  ) : (
                    <ChevronDown className="size-3" />
                  )}
                  选集
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  className="h-9 flex-1 px-3 text-xs sm:flex-none lg:h-7 lg:px-2.5"
                  disabled={castingKey !== null}
                  onClick={() => handleCast(magnet, title || magnet.display_name)}
                >
                  {isCastingMain ? (
                    <Loader2 className="size-3 animate-spin" />
                  ) : (
                    <Zap className="size-3" />
                  )}
                  秒播
                </Button>
              </div>
            </div>

            {isOpen ? (
              <div className="max-h-56 space-y-1.5 overflow-y-auto border-t border-border/70 pt-2">
                {files.length === 0 ? (
                  <p className="py-1.5 text-center text-[11px] text-muted-foreground">
                    {isInspecting
                      ? "正在通过 TorrServer 读取文件列表..."
                      : "暂无多文件列表，可直接点击「秒播」播放主视频"}
                  </p>
                ) : (
                  files.map((f) => {
                    const epKey = `${magnet.info_hash}_${f.index}`;
                    const isCastingEp = castingKey === epKey;
                    return (
                      <div
                        key={f.index}
                        className="flex items-center justify-between gap-2 rounded-lg bg-muted/60 px-2.5 py-2 lg:py-1.5"
                      >
                        <div className="flex min-w-0 flex-1 items-center gap-2">
                          <FileVideo className="size-3.5 shrink-0 text-muted-foreground" />
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-xs font-medium text-foreground">
                              {f.name}
                            </p>
                            <p className="text-[10px] text-muted-foreground tabular-nums">
                              {formatBytes(f.sizeBytes)}
                              {f.subtitles?.length ? ` · ${f.subtitles.length} 条字幕` : ""}
                            </p>
                          </div>
                        </div>
                        <Button
                          type="button"
                          size="sm"
                          variant="secondary"
                          className="h-9 shrink-0 px-3 text-xs lg:h-7 lg:px-2.5"
                          disabled={castingKey !== null}
                          onClick={() => handleCast(magnet, f.name, f.index)}
                        >
                          {isCastingEp ? <Loader2 className="size-3 animate-spin" /> : null}
                          播放
                        </Button>
                      </div>
                    );
                  })
                )}
              </div>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}
