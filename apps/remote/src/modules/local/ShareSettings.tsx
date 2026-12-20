import { useState } from "react";
import { FolderPlus, Loader2, Plus } from "lucide-react";
import { type LocalPage } from "@sniffcast/shared";
import { Button } from "@sniffcast/ui/button";
import { Input } from "@sniffcast/ui/input";
import { cn } from "@sniffcast/ui/utils";
import { remoteApi } from "@/modules/hooks/client";

interface ShareSettingsProps {
  page: LocalPage;
  reload: () => void;
  isTouch?: boolean;
}

export function ShareSettings({ page, reload, isTouch = false }: ShareSettingsProps) {
  const [path, setPath] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [pendingPath, setPendingPath] = useState("");
  const [removing, setRemoving] = useState("");
  const suggestions = page.suggestions.filter(
    (s) => !page.items.some((item) => item.path === s.path),
  );
  const btnSize = isTouch ? "default" : "sm";
  const btnHeight = isTouch ? "h-9 px-3" : "";

  async function change(action: "add" | "remove", value: string) {
    setSaving(true);
    setPendingPath(action === "add" ? value : "");
    setError("");
    try {
      await remoteApi.changeShare(action, value);
      setPath("");
      setRemoving("");
      reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
      setPendingPath("");
    }
  }

  return (
    <fieldset
      disabled={saving}
      className="flex h-full min-h-0 min-w-0 flex-col gap-3 overflow-y-auto overscroll-contain rounded-xl border border-border bg-muted/30 p-3 text-xs [scrollbar-gutter:stable]"
    >
      <p className="leading-5 text-muted-foreground">
        共享后，局域网内能打开遥控台的设备都能浏览和投屏这些文件夹中的音视频。请仅在可信网络中使用。
      </p>

      {page.items.length > 0 ? (
        <div className="space-y-2">
          {page.items.map((item) => (
            <div key={item.id} className="flex flex-wrap items-center gap-2">
              <span className="min-w-0 flex-1 break-all text-foreground">{item.path}</span>
              {removing === item.id ? (
                <div className="flex shrink-0 items-center gap-1.5">
                  <Button
                    type="button"
                    variant="ghost"
                    size={btnSize}
                    className={btnHeight}
                    onClick={() => setRemoving("")}
                  >
                    取消
                  </Button>
                  <Button
                    type="button"
                    variant="destructive"
                    size={btnSize}
                    className={btnHeight}
                    onClick={() => void change("remove", item.id)}
                  >
                    确认停止
                  </Button>
                </div>
              ) : (
                <Button
                  type="button"
                  variant="outline"
                  size={btnSize}
                  className={cn("shrink-0", btnHeight)}
                  onClick={() => setRemoving(item.id)}
                >
                  停止共享
                </Button>
              )}
            </div>
          ))}
        </div>
      ) : (
        <div className="rounded-lg border border-dashed border-border px-3 py-2.5 text-center leading-5 text-muted-foreground">
          尚未添加共享目录，请点击下方快捷文件夹或粘贴完整路径。
        </div>
      )}

      {suggestions.length > 0 && (
        <div className="space-y-1.5">
          <span className="block text-[11px] text-muted-foreground">点击直接共享常用文件夹</span>
          <div className="flex flex-wrap gap-2">
            {suggestions.map((s) => (
              <Button
                key={s.path}
                type="button"
                variant="outline"
                size={btnSize}
                className={cn("max-w-full", btnHeight)}
                title={s.path}
                aria-label={`添加共享文件夹 ${s.name}`}
                onClick={() => void change("add", s.path)}
              >
                {pendingPath === s.path ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <FolderPlus className="size-3.5" />
                )}
                <span className="truncate">{s.name}</span>
              </Button>
            ))}
          </div>
        </div>
      )}

      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          const trimmed = path.trim();
          if (trimmed) void change("add", trimmed);
        }}
      >
        <Input
          value={path}
          onChange={(e) => setPath(e.target.value)}
          className={cn("min-w-0 flex-1", isTouch && "h-10")}
          aria-label="电脑文件夹路径"
          placeholder="粘贴完整文件夹路径"
        />
        <Button
          type="submit"
          className={cn("shrink-0", isTouch && "h-10 px-3.5")}
          disabled={!path.trim()}
        >
          <Plus className="size-4" />
          共享
        </Button>
      </form>

      {error && (
        <p role="alert" className="text-destructive">
          {error}
        </p>
      )}
    </fieldset>
  );
}
