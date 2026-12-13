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
    <div className="space-y-3">
      {/* Universal paste & cast box */}
      <Card>
        <CardContent className="p-3 space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 text-xs font-semibold">
              <Link2 className="size-3.5 text-primary" />
              万能链接投屏
            </span>
            <Badge
              variant={detectedKind === "unknown" ? "outline" : "default"}
              className="text-[10px]"
            >
              {KIND_LABELS[detectedKind]}
            </Badge>
          </div>

          <Input
            value={rawInput}
            onChange={(e) => setRawInput(e.target.value)}
            placeholder="粘贴 magnet:?xt=urn:btih:... / YouTube / .m3u8 / .mp4"
          />

          <div className="flex items-center gap-1.5">
            <Input
              value={customTitle}
              onChange={(e) => setCustomTitle(e.target.value)}
              placeholder="自定义片名（可选）"
              className="flex-1"
            />
            {detectedKind === "youtube" && (
              <div className="w-[88px] shrink-0">
                <Select
                  value={ytQuality}
                  onValueChange={(v) => setYtQuality(v as YouTubeQuality)}
                >
                  <SelectTrigger>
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
          <div className="flex items-center justify-between gap-2 pt-1 border-t border-border/70">
            <span className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
              <Subtitles className="size-3.5 text-primary" />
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
      <div className="space-y-2">
        <div className="flex items-center justify-between px-0.5">
          <span className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
            <Magnet className="size-3.5 text-amber-500" />
            本页扫描到的磁力资源 ({magnets.length})
          </span>
          <span className="text-[10px] text-muted-foreground">
            网页内已自动注入 ⚡ 按钮
          </span>
        </div>

        {magnets.length === 0 ? (
          <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border py-7 px-4 text-center">
            <Magnet className="size-6 text-muted-foreground/50 mb-2" />
            <p className="text-xs font-medium">当前页面未检测到磁力链接</p>
            <p className="mt-1 text-[11px] text-muted-foreground">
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
                className="transition-colors hover:border-amber-500/40"
              >
                <CardContent className="p-3 space-y-2">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 flex-1 space-y-1">
                      <p className="line-clamp-2 text-xs font-medium leading-snug">
                        {m.displayName}
                      </p>
                      <div className="flex items-center gap-1.5 text-[10px] text-muted-foreground">
                        <Badge variant="outline" className="font-mono text-[9px]">
                          {m.infoHash.slice(0, 10)}
                        </Badge>
                        {m.sizeText && <span>{m.sizeText}</span>}
                        {files.length > 1 && (
                          <Badge variant="default" className="text-[9px]">
                            共 {files.length} 集
                          </Badge>
                        )}
                      </div>
                    </div>

                    <div className="flex items-center gap-1 shrink-0">
                      <Button
                        size="sm"
                        variant="outline"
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
                    <div className="space-y-1.5 border-t border-border/70 pt-2">
                      {files.length === 0 ? (
                        <p className="text-[11px] text-muted-foreground text-center py-2">
                          {isInspecting
                            ? "正在通过 TorrServer 解析种子文件列表..."
                            : "暂无多文件信息，可直接点「秒播」起播主视频"}
                        </p>
                      ) : (
                        files.map((f) => (
                          <div
                            key={f.index}
                            className="flex items-center justify-between gap-2 rounded-lg bg-muted/55 px-2.5 py-1.5"
                          >
                            <div className="flex items-center gap-1.5 min-w-0">
                              <FileVideo className="size-3.5 shrink-0 text-primary" />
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
