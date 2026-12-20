import { useState } from "react";
import type { CatalogYouTubeItem, YouTubeQuality } from "@sniffcast/shared";
import { Cast, ExternalLink, ShieldCheck, Youtube } from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@sniffcast/ui/select";
import { Switch } from "@sniffcast/ui/switch";
import { cn } from "@sniffcast/ui/utils";
import { buildYouTubeQualityOptions } from "@/modules/sniff/helpers";
import { ResponsiveModal } from "@/modules/viewport/ResponsiveModal";
import { useViewport } from "@/modules/viewport/useViewport";

const YOUTUBE_QUALITY_CHOICES = buildYouTubeQualityOptions();

interface YouTubeOptionsDialogProps {
  item: CatalogYouTubeItem | null;
  onOpenChange: (open: boolean) => void;
  onCast: (
    item: CatalogYouTubeItem,
    options: { quality: YouTubeQuality; sponsorblock: boolean }
  ) => void;
  onOpenInSniff: (item: CatalogYouTubeItem) => void;
}

export function YouTubeOptionsDialog({
  item,
  onOpenChange,
  onCast,
  onOpenInSniff,
}: YouTubeOptionsDialogProps) {
  const { isDesktop } = useViewport();
  const isTouch = !isDesktop;
  const [quality, setQuality] = useState<YouTubeQuality>("best");
  const [sponsorblock, setSponsorblock] = useState(true);

  if (!item) return null;

  return (
    <ResponsiveModal
      open={Boolean(item)}
      onOpenChange={onOpenChange}
      desktopClassName="max-w-md"
      title={
        <>
          <Youtube className="size-4 text-muted-foreground" />
          <span>YouTube 投屏选项</span>
        </>
      }
      description={<span className="line-clamp-2 break-words">{item.title}</span>}
    >
      <div className="min-w-0 space-y-4 pt-1">
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-foreground">画质偏好</label>
          <Select
            value={quality}
            onValueChange={(v) => setQuality(v as YouTubeQuality)}
          >
            <SelectTrigger
              className={cn(isTouch ? "h-10 text-sm" : "h-9 text-xs")}
              aria-label="选择 YouTube 画质"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {YOUTUBE_QUALITY_CHOICES.map((opt) => (
                <SelectItem key={opt.value} value={opt.value}>
                  {opt.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <div
          className={cn(
            "flex items-center justify-between gap-3 rounded-xl border border-border bg-muted/35 px-3",
            isTouch ? "py-3" : "py-2.5"
          )}
        >
          <div className="flex min-w-0 items-center gap-2.5">
            <ShieldCheck className="size-4 shrink-0 text-muted-foreground" />
            <div className="min-w-0">
              <p className="text-xs font-medium text-foreground">
                跳过片头与推广片段
              </p>
              <p className="text-[11px] text-muted-foreground">
                {isTouch
                  ? "自动跳过视频中的推广与赞助片段"
                  : "启用 SponsorBlock 自动跳过推广段落"}
              </p>
            </div>
          </div>
          <Switch
            className="shrink-0"
            checked={sponsorblock}
            onCheckedChange={setSponsorblock}
          />
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className={cn(
              "gap-1 px-2.5 text-muted-foreground",
              isTouch ? "h-10 text-sm" : "h-8 text-xs"
            )}
            onClick={() => {
              onOpenChange(false);
              onOpenInSniff(item);
            }}
          >
            <ExternalLink className="size-3.5" />
            在解析页打开
          </Button>

          <Button
            type="button"
            size="sm"
            className={cn(
              "gap-1.5 px-4 font-medium",
              isTouch ? "h-10 flex-1 text-sm sm:flex-none" : "h-8 text-xs"
            )}
            onClick={() => {
              onOpenChange(false);
              onCast(item, { quality, sponsorblock });
            }}
          >
            <Cast className="size-3.5" />
            立即投屏
          </Button>
        </div>
      </div>
    </ResponsiveModal>
  );
}
