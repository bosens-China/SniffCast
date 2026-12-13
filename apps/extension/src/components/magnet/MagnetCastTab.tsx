import { useState } from "react";
import {
  Cast,
  ChevronDown,
  ChevronUp,
  FileVideo,
  Link2,
  Loader2,
  Magnet,
  Subtitles,
  Zap,
} from "lucide-react";
import {
  detectInputKind,
  formatBytes,
  type MagnetCandidate,
  type SubtitleMode,
  type YouTubeQuality,
} from "@sniffcast/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useAppStore } from "@/store/useAppStore";

const KIND_LABELS: Record<ReturnType<typeof detectInputKind>, string> = {
  magnet: "已识别：磁力链接 (4K 边下边播)",
  youtube: "已识别：YouTube 链接 (无广告混流)",
  hls: "已识别：HLS (.m3u8) 视频流",
  direct_url: "已识别：视频直链",
  unknown: "支持粘贴 magnet:? / YouTube / .m3u8 / .mp4",
};

export function MagnetCastTab() {
  const tabSnapshot = useAppStore((s) => s.tabSnapshot);
  const selectedDevice = useAppStore((s) => s.selectedDevice);
  const busyAction = useAppStore((s) => s.busyAction);
  const magnetFilesByHash = useAppStore((s) => s.magnetFilesByHash);
  const inspectMagnet = useAppStore((s) => s.inspectMagnet);
  const castMagnet = useAppStore((s) => s.castMagnet);
  const castManualInput = useAppStore((s) => s.castManualInput);

  const [rawInput, setRawInput] = useState("");
  const [customTitle, setCustomTitle] = useState("");
  const [subtitleMode, setSubtitleMode] = useState<SubtitleMode>("auto");
  const [ytQuality, setYtQuality] = useState<YouTubeQuality>("4k");
  const [expandedHash, setExpandedHash] = useState<string | null>(null);

  const detectedKind = detectInputKind(rawInput);
  const magnets = tabSnapshot?.magnets || [];

  async function handleManualCast() {
    await castManualInput(rawInput, customTitle, {
      ytQuality,
      sponsorblock: true,
      subtitleMode,
    });
  }

  async function toggleFiles(m: MagnetCandidate) {
    if (expandedHash === m.infoHash) {
      setExpandedHash(null);
      return;
    }
    setExpandedHash(m.infoHash);
    if (!magnetFilesByHash[m.infoHash] && !m.files) {
      await inspectMagnet(m.magnetUri, m.infoHash);
    }
  }

  return (
    <div className="space-y-2">
      {/* Universal paste & cast box */}
      <Card>
        <CardContent className="p-2.5 space-y-2">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 text-xs font-semibold shrink-0">
              <Link2 className="size-3.5 text-muted-foreground" />
              万能链接投屏
            </span>
            <Badge
              variant={detectedKind === "unknown" ? "outline" : "default"}
              className="max-w-[228px] truncate px-1.5 py-0 text-[10px]"
            >
              {KIND_LABELS[detectedKind]}
            </Badge>
          </div>

          <Input
            value={rawInput}
            onChange={(e) => setRawInput(e.target.value)}
            placeholder="粘贴 magnet:?xt=urn:btih:... / YouTube / .m3u8 / .mp4"
            className="h-7.5 text-xs"
          />

          <div className="flex items-center gap-1.5">
            <Input
              value={customTitle}
              onChange={(e) => setCustomTitle(e.target.value)}
              placeholder="自定义片名（可选）"
              className="h-7.5 flex-1 text-xs"
            />
            {detectedKind === "youtube" && (
              <div className="w-[84px] shrink-0">
                <Select
                  value={ytQuality}
                  onValueChange={(v) => setYtQuality(v as YouTubeQuality)}
                >
                  <SelectTrigger className="h-7.5 text-xs">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="4k">4K</SelectItem>
                    <SelectItem value="1440p">2K</SelectItem>
                    <SelectItem value="1080p">1080p</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            )}
            <Button
              size="sm"
              className="h-7.5 px-2.5"
              disabled={!selectedDevice || !rawInput.trim() || busyAction !== null}
              onClick={() => void handleManualCast()}
            >
              {busyAction === "manual_url" ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Cast className="size-3.5" />
              )}
              一键投屏
            </Button>
          </div>

          {/* Subtitle preference for magnet movies */}
          <div className="flex items-center justify-between gap-2 pt-1.5 border-t border-border/70">
            <span className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
              <Subtitles className="size-3.5 text-muted-foreground" />
              磁力字幕策略
            </span>
            <div className="w-[165px]">
              <Select
                value={subtitleMode}
                onValueChange={(v) => setSubtitleMode(v as SubtitleMode)}
              >
                <SelectTrigger className="h-7 text-[11px]">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="auto">自动（优先内嵌/软封）</SelectItem>
                  <SelectItem value="embedded">仅保留内嵌字幕</SelectItem>
                  <SelectItem value="external_soft">外挂无损封装 MKV</SelectItem>
                  <SelectItem value="burn_in">硬字幕烧录（保底可见）</SelectItem>
                  <SelectItem value="off">关闭字幕</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Page-detected magnet links */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between px-0.5">
          <span className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
            <Magnet className="size-3.5 text-muted-foreground" />
            本页扫描到的磁力资源 ({magnets.length})
          </span>
          <span className="text-[10px] text-muted-foreground">
            网页内已自动注入 ⚡ 按钮
          </span>
        </div>

        {magnets.length === 0 ? (
          <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border px-4 py-5 text-center">
            <Magnet className="mb-1.5 size-6 text-muted-foreground/50" />
            <p className="text-xs font-medium">当前页面未检测到磁力链接</p>
            <p className="mt-1 text-[11px] text-muted-foreground leading-snug">
              打开包含 <code className="rounded bg-muted px-1">magnet:?</code>{" "}
              的影视资源页会自动列出，或直接在上方粘贴投屏。
            </p>
          </div>
        ) : (
          magnets.map((m) => {
            const files = magnetFilesByHash[m.infoHash] || m.files || [];
            const isOpen = expandedHash === m.infoHash;
            const isInspecting = busyAction === `inspect_${m.infoHash}`;

            return (
              <Card
                key={m.id}
                className="transition-colors hover:border-foreground/25"
              >
                <CardContent className="p-2.5 space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0 flex-1 space-y-1">
                      <p
                        className="line-clamp-1 text-xs font-medium leading-snug"
                        title={m.displayName}
                      >
                        {m.displayName}
                      </p>
                      <div className="flex items-center gap-1.5 text-[10px] text-muted-foreground">
                        <Badge
                          variant="outline"
                          className="px-1.5 py-0 font-mono text-[9px]"
                        >
                          {m.infoHash.slice(0, 10)}
                        </Badge>
                        {m.sizeText && <span>{m.sizeText}</span>}
                        {files.length > 1 && (
                          <Badge
                            variant="secondary"
                            className="px-1.5 py-0 text-[9px]"
                          >
                            共 {files.length} 集
                          </Badge>
                        )}
                      </div>
                    </div>

                    <div className="flex items-center gap-1 shrink-0">
                      <Button
                        size="sm"
                        variant="outline"
                        className="h-7 px-2"
                        onClick={() => void toggleFiles(m)}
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
                        size="sm"
                        className="h-7 px-2"
                        disabled={!selectedDevice || busyAction !== null}
                        onClick={() =>
                          void castMagnet(
                            m.magnetUri,
                            m.displayName,
                            subtitleMode
                          )
                        }
                      >
                        <Zap className="size-3" />
                        秒播
                      </Button>
                    </div>
                  </div>

                  {isOpen && (
                    <div className="max-h-40 overflow-y-auto space-y-1 border-t border-border/70 pt-1.5">
                      {files.length === 0 ? (
                        <p className="py-1.5 text-center text-[11px] text-muted-foreground">
                          {isInspecting
                            ? "正在通过 TorrServer 解析种子文件列表..."
                            : "暂无多文件信息，可直接点「秒播」起播主视频"}
                        </p>
                      ) : (
                        files.map((f) => (
                          <div
                            key={f.index}
                            className="flex items-center justify-between gap-2 rounded-lg bg-muted/55 px-2 py-1"
                          >
                            <div className="flex items-center gap-1.5 min-w-0">
                              <FileVideo className="size-3.5 shrink-0 text-muted-foreground" />
                              <div className="min-w-0">
                                <p className="truncate text-[11px] font-medium">
                                  {f.name}
                                </p>
                                <p className="text-[10px] text-muted-foreground">
                                  {formatBytes(f.sizeBytes)}
                                  {f.subtitles?.length
                                    ? ` · ${f.subtitles.length} 条字幕`
                                    : ""}
                                </p>
                              </div>
                            </div>
                            <Button
                              size="sm"
                              variant="secondary"
                              className="h-6 px-2 text-[11px]"
                              disabled={!selectedDevice || busyAction !== null}
                              onClick={() =>
                                void castMagnet(
                                  m.magnetUri,
                                  f.name,
                                  subtitleMode,
                                  f.index
                                )
                              }
                            >
                              播放
                            </Button>
                          </div>
                        ))
                      )}
                    </div>
                  )}
                </CardContent>
              </Card>
            );
          })
        )}
      </div>
    </div>
  );
}
