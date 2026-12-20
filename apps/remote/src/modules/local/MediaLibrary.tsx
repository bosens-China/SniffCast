import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  Cast,
  ChevronRight,
  FileMusic,
  FileVideo,
  Folder,
  Loader2,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import { formatBytes, type LocalEntry, type LocalPage, type LocalQuery } from "@sniffcast/shared";
import { Button } from "@sniffcast/ui/button";
import { Input } from "@sniffcast/ui/input";
import { cn } from "@sniffcast/ui/utils";
import { remoteApi } from "@/modules/hooks/client";
import { ShareSettings } from "./ShareSettings";

interface MediaLibraryProps {
  onCast: (entry: LocalEntry) => void;
  isTouch?: boolean;
  onBack?: () => void;
}

const icons = { folder: Folder, audio: FileMusic, video: FileVideo };

export function MediaLibrary({ onCast, isTouch = false, onBack }: MediaLibraryProps) {
  const [trail, setTrail] = useState<LocalEntry[]>([]);
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [all, setAll] = useState(false);
  const [sort, setSort] = useState<LocalQuery["sort"]>("name");
  const [offset, setOffset] = useState(0);
  const [version, setVersion] = useState(0);
  const [managing, setManaging] = useState(false);
  const [result, setResult] = useState<{ key: string; page?: LocalPage; error?: string }>();
  const listRef = useRef<HTMLDivElement>(null);
  const folder = trail.at(-1)?.id || "";
  const key = JSON.stringify([folder, query, all, sort, offset, version]);
  const isLoading = result?.key !== key;
  const page = result?.page;
  const error = result?.key === key ? result.error : "";
  const root = !all && !query && !folder;
  const reload = () => setVersion((n) => n + 1);

  useEffect(() => {
    let current = true;
    void remoteApi.browseLocal({ folder, query, all_files: all, sort, offset }).then(
      (data) => {
        if (!current) return;
        setResult({ key, page: data });
        if (listRef.current) listRef.current.scrollTop = 0;
      },
      (err) => {
        if (current) setResult({ key, error: err instanceof Error ? err.message : "无法读取媒体库" });
      },
    );
    return () => {
      current = false;
    };
  }, [key, folder, query, all, sort, offset]);

  function navigate(next: LocalEntry[], showAll = false) {
    setTrail(next);
    setAll(showAll);
    setText("");
    setQuery("");
    setOffset(0);
    setManaging(false);
  }

  const showShareSettings = managing && Boolean(page?.admin) && root;
  const bodyHeightClass = isTouch ? "h-[404px]" : "h-[364px]";
  const emptyMessage = root
    ? managing
      ? "尚未添加共享目录，请在上方选择快捷文件夹或粘贴完整路径。"
      : page?.admin
        ? "暂无共享目录，点击「管理共享」添加文件夹。"
        : "暂无共享目录。请在网关电脑上通过 127.0.0.1 打开遥控台，进入「本地投屏」管理共享。"
    : query
      ? "没有匹配的文件，请换个关键词。"
      : "没有可播放的音视频文件。";

  return (
    <fieldset className={cn("min-w-0 space-y-3 text-xs", isTouch ? "mt-0" : "mt-4")}>
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          {onBack && (
            <Button
              type="button"
              variant="ghost"
              size={isTouch ? "default" : "sm"}
              className={cn("-ml-2 shrink-0", isTouch && "h-9 px-2.5")}
              onClick={onBack}
            >
              <ArrowLeft className="size-4" />
              返回
            </Button>
          )}
          <h3 className="truncate text-sm font-semibold">电脑片库</h3>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {root && (page?.admin || managing) && (
            <Button
              type="button"
              variant="ghost"
              size={isTouch ? "default" : "sm"}
              className={cn(isTouch && "h-9 px-2.5 text-muted-foreground")}
              onClick={() => setManaging(!managing)}
            >
              {managing ? "完成" : "管理共享"}
            </Button>
          )}
          <Button
            type="button"
            variant="ghost"
            size={isTouch ? "icon" : "icon-sm"}
            className={cn(isTouch && "size-9")}
            aria-label="刷新媒体库"
            onClick={reload}
          >
            <RefreshCw className={cn(isTouch ? "size-4" : "size-3.5", isLoading && "animate-spin")} />
          </Button>
        </div>
      </div>

      <div className={cn("flex min-w-0 flex-col gap-3", bodyHeightClass)}>
        {showShareSettings && page ? (
          <ShareSettings page={page} reload={reload} isTouch={isTouch} />
        ) : (
          <>
            <form
              className="flex shrink-0 gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                setQuery(text.trim());
                setOffset(0);
                setManaging(false);
                reload();
              }}
            >
              <div className="relative min-w-0 flex-1">
                <Input
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  maxLength={150}
                  className={cn(isTouch ? "h-10 pr-10 text-sm" : "pr-8")}
                  aria-label="搜索电脑媒体库"
                  placeholder="在所有共享文件夹中搜索"
                />
                {(text || query) && (
                  <button
                    type="button"
                    aria-label="清除搜索"
                    className={cn(
                      "absolute inset-y-0 right-0 flex cursor-pointer items-center justify-center text-muted-foreground hover:text-foreground",
                      isTouch ? "w-10" : "px-2",
                    )}
                    onClick={() => {
                      setText("");
                      setQuery("");
                      setOffset(0);
                    }}
                  >
                    <X className="size-4" />
                  </button>
                )}
              </div>
              <Button
                type="submit"
                variant="secondary"
                className={cn("shrink-0", isTouch && "h-10 w-11 px-0")}
                aria-label="搜索媒体"
              >
                <Search className="size-4" />
              </Button>
            </form>

            <div className={cn("flex shrink-0 items-center justify-between gap-2", isTouch ? "h-10" : "h-8")}>
              {query ? (
                <span className="truncate text-muted-foreground">“{query}” 的搜索结果</span>
              ) : (
                <div className={cn("flex shrink-0 items-center rounded-lg bg-muted", isTouch ? "p-1" : "p-0.5")}>
                  {["文件夹", "全部媒体"].map((label, i) => (
                    <button
                      type="button"
                      key={label}
                      aria-pressed={all === Boolean(i)}
                      onClick={() => navigate([], Boolean(i))}
                      className={cn(
                        "cursor-pointer rounded-md text-muted-foreground transition-colors",
                        isTouch ? "h-9 px-3.5 text-xs" : "px-2.5 py-1.5",
                        all === Boolean(i) && "bg-card font-medium text-foreground shadow-2xs",
                      )}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              )}
              {!root && (
                <select
                  aria-label="媒体排序"
                  value={sort}
                  onChange={(e) => {
                    setSort(e.target.value as LocalQuery["sort"]);
                    setOffset(0);
                  }}
                  className={cn(
                    "rounded-md border border-border bg-card text-foreground",
                    isTouch ? "h-9.5 px-2.5 text-xs" : "px-2 py-1.5",
                  )}
                >
                  <option value="name">按名称</option>
                  <option value="recent">最近修改</option>
                  <option value="size">大小优先</option>
                </select>
              )}
            </div>

            <div
              ref={listRef}
              className="min-h-0 flex-1 overflow-y-auto overscroll-contain rounded-xl border border-border [scrollbar-gutter:stable]"
            >
              {folder && !query && (
                <button
                  type="button"
                  onClick={() => navigate(trail.slice(0, -1))}
                  className={cn(
                    "sticky top-0 z-10 flex w-full cursor-pointer items-center gap-2 border-b border-border bg-card/95 px-3 text-left text-muted-foreground backdrop-blur-xs hover:text-foreground",
                    isTouch ? "min-h-10" : "min-h-8.5",
                  )}
                >
                  <ArrowLeft className="size-3.5 shrink-0" />
                  <span className="truncate">上一级 · {trail.map((e) => e.name).join(" / ")}</span>
                </button>
              )}

              {error ? (
                <div className="flex h-full items-center justify-center px-4 text-center">
                  <p role="alert" className="text-destructive">
                    {error}
                  </p>
                </div>
              ) : !page ? (
                <div className="flex h-full items-center justify-center gap-2 text-muted-foreground" role="status">
                  <Loader2 className="size-4 animate-spin" />
                  <span>正在读取媒体库</span>
                </div>
              ) : (
                <div
                  className={cn(
                    "flex min-h-full flex-col transition-opacity duration-150",
                    isLoading && "pointer-events-none opacity-60",
                  )}
                >
                  {page.skipped > 0 && (
                    <p className="border-b border-border bg-muted/30 px-3 py-1.5 text-[11px] text-muted-foreground">
                      部分文件或目录无法读取，已跳过。
                    </p>
                  )}
                  {page.items.length === 0 ? (
                    <div className="flex flex-1 items-center justify-center px-4 py-6 text-center leading-5 text-muted-foreground">
                      {emptyMessage}
                    </div>
                  ) : (
                    <div className="divide-y divide-border">
                      {page.items.map((entry) => {
                        const Icon = icons[entry.kind];
                        const directory = entry.kind === "folder";
                        return (
                          <button
                            key={entry.id}
                            type="button"
                            title={entry.name}
                            onClick={() => (directory ? navigate([...trail, entry]) : onCast(entry))}
                            className={cn(
                              "flex w-full cursor-pointer items-center gap-3 px-3 text-left transition-colors hover:bg-muted",
                              isTouch ? "min-h-13 py-3" : "py-2.5",
                            )}
                          >
                            <Icon className="size-4 shrink-0 text-muted-foreground" />
                            <span className="min-w-0 flex-1">
                              <span className="block truncate text-sm text-foreground">{entry.name}</span>
                              {!directory && (
                                <span className="mt-0.5 block truncate text-muted-foreground">
                                  {formatBytes(entry.size)}
                                  {(query || all) && ` · ${entry.parent}`}
                                </span>
                              )}
                            </span>
                            {directory ? (
                              <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
                            ) : (
                              <span className="inline-flex shrink-0 items-center gap-1 font-medium text-foreground">
                                <Cast className="size-3.5" />
                                投屏
                              </span>
                            )}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}
            </div>

            <div className={cn("flex shrink-0 items-center justify-between gap-2", isTouch ? "h-9.5" : "h-7")}>
              {page && (offset > 0 || page.total > page.items.length) ? (
                <>
                  <Button
                    type="button"
                    variant="outline"
                    size={isTouch ? "default" : "sm"}
                    className={cn(isTouch && "h-9.5 px-3.5")}
                    disabled={!offset || isLoading}
                    onClick={() => setOffset(Math.max(0, offset - 80))}
                  >
                    上一页
                  </Button>
                  <span className="tabular-nums text-muted-foreground">
                    {offset + 1}–{offset + page.items.length} / {page.total}
                  </span>
                  <Button
                    type="button"
                    variant="outline"
                    size={isTouch ? "default" : "sm"}
                    className={cn(isTouch && "h-9.5 px-3.5")}
                    disabled={offset + page.items.length >= page.total || isLoading}
                    onClick={() => setOffset(offset + page.items.length)}
                  >
                    下一页
                  </Button>
                </>
              ) : (
                <span className="tabular-nums text-muted-foreground">
                  {page ? `共 ${page.total} 项` : ""}
                </span>
              )}
            </div>
          </>
        )}
      </div>
    </fieldset>
  );
}
