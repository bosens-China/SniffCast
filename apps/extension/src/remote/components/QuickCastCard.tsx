import { useState } from "react";
import {
  TEST_CAST_MODES,
  type PlaybackStatus,
  type TestCastMode,
} from "@sniffcast/shared";
import { FlaskConical, Play, Send } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { remoteApi } from "../client";

interface QuickCastCardProps {
  onCastSuccess: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function QuickCastCard({ onCastSuccess, onToast }: QuickCastCardProps) {
  const [url, setUrl] = useState("");
  const [title, setTitle] = useState("");
  const [castingUrl, setCastingUrl] = useState(false);
  const [testingMode, setTestingMode] = useState<TestCastMode | null>(null);

  const handleCastUrl = async () => {
    const trimmedUrl = url.trim();
    if (!trimmedUrl) {
      onToast("请先输入视频链接", true);
      return;
    }
    setCastingUrl(true);
    try {
      const status = await remoteApi.castDirect({
        url: trimmedUrl,
        title: title.trim(),
      });
      onCastSuccess(status);
      onToast("已推送至电视播放");
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setCastingUrl(false);
    }
  };

  const handleCastTest = async (mode: TestCastMode) => {
    setTestingMode(mode);
    onToast("正在准备测试视频并推向电视...");
    try {
      const status = await remoteApi.castTest(mode);
      onCastSuccess(status);
      onToast("测试视频已发出，请观察电视画面与字幕");
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setTestingMode(null);
    }
  };

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
          <Send className="size-4 text-primary" />
          <span>粘贴直链投屏</span>
        </div>
        <Badge variant="outline">支持 .mp4 / .mkv / .m3u8</Badge>
      </CardHeader>

      <CardContent className="flex flex-col gap-2.5">
        <Input
          type="url"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              void handleCastUrl();
            }
          }}
          placeholder="粘贴视频链接 http(s)://..."
        />

        <div className="flex items-center gap-2">
          <Input
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                void handleCastUrl();
              }
            }}
            placeholder="自定义标题（可选）"
            className="flex-1"
          />
          <Button
            type="button"
            onClick={() => void handleCastUrl()}
            disabled={castingUrl}
          >
            <Play className="size-3.5" />
            {castingUrl ? "推送中..." : "立即投屏"}
          </Button>
        </div>

        <div className="flex flex-col gap-2 border-t border-dashed border-border pt-2.5">
          <div className="flex items-center gap-1.5 text-[11px] font-medium text-muted-foreground">
            <FlaskConical className="size-3.5" />
            <span>一键联调测试</span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {TEST_CAST_MODES.map(({ mode, label }) => (
              <Button
                key={mode}
                type="button"
                variant="outline"
                size="sm"
                data-test={mode}
                disabled={testingMode !== null}
                onClick={() => void handleCastTest(mode)}
              >
                <Play className="size-3" />
                {testingMode === mode ? "准备中..." : label}
              </Button>
            ))}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
