import { useEffect, useRef, useState } from "react";
import {
  Cast,
  ChevronDown,
  ChevronRight,
  FileUp,
  FolderOpen,
  HardDrive,
  Tv2,
} from "lucide-react";
import {
  DIRECT_UPLOAD_LIMIT,
  uploadAndCastLocal,
  type DlnaDevice,
  type LocalSource,
  type PlaybackStatus,
  type SelectUploadGoal,
  type UploadGoal,
} from "@sniffcast/shared";
import { Button } from "@sniffcast/ui/button";
import { cn } from "@sniffcast/ui/utils";
import type { RequireDeviceFn } from "@/modules/devices/helpers";
import { remoteApi } from "@/modules/hooks/client";
import { ResponsiveModal } from "@/modules/viewport/ResponsiveModal";
import { useViewport } from "@/modules/viewport/useViewport";
import { MediaLibrary } from "./MediaLibrary";
import { UploadProgressCard } from "./UploadProgressCard";

interface Props {
  device: DlnaDevice | null;
  onSelectDevice: () => void;
  onRequireDevice?: RequireDeviceFn;
  onCastSuccess: (status: PlaybackStatus, expand?: boolean) => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function LocalCastDialog({ device, onSelectDevice, onRequireDevice, onCastSuccess, onToast }: Props) {
  const { isDesktop } = useViewport();
  const isTouch = !isDesktop;
  const [open, setOpen] = useState(false);
  const [touchView, setTouchView] = useState<"hub" | "library">("hub");
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [progress, setProgress] = useState<{ loaded: number; size: number; speed: number } | null>(null);
  const [busy, setBusy] = useState("");
  const [playing, setPlaying] = useState(false);
  const [fitPortrait, setFitPortrait] = useState(true);
  const [goal, setGoal] = useState<UploadGoal | null>(null);
  const [changing, setChanging] = useState(false);
  const [tailReady, setTailReady] = useState(false);
  const [error, setError] = useState("");
  const picker = useRef<HTMLInputElement>(null);
  const transfer = useRef<AbortController | null>(null);
  const choose = useRef<SelectUploadGoal | null>(null);

  useEffect(() => () => {
    transfer.current?.abort("cancel");
  }, []);

  const large = Boolean(progress && progress.size > DIRECT_UPLOAD_LIMIT);
  const label = !progress
    ? "正在投屏"
    : tailReady
      ? "剩余部分已就绪"
      : goal === "all"
        ? "上传完整视频"
        : goal === "remaining"
          ? "上传剩余部分"
          : large
            ? playing
              ? "按需播放"
              : "准备播放"
            : "正在上传";
  const triggerProgress = progress
    ? tailReady
      ? "就绪"
      : large && !goal
        ? "按需"
        : `${progress.size > 0 ? Math.min(100, Math.floor((progress.loaded / progress.size) * 100)) : 0}%`
    : "";

  async function changeGoal(next: UploadGoal) {
    const select = choose.current;
    if (!select || changing) return;
    setChanging(true);
    setError("");
    try {
      await select(next);
      if (select !== choose.current) return;
      setGoal(next);
      if (next === "all") setTailReady(false);
    } catch (err) {
      if (select === choose.current) setError(err instanceof Error ? err.message : "无法调整上传范围");
    } finally {
      if (select === choose.current) setChanging(false);
    }
  }

  function selectDevice() {
    setOpen(false);
    onSelectDevice();
  }

  async function cast(name: string, input: File | LocalSource, resolvedDevice?: DlnaDevice) {
    const targetDevice = resolvedDevice ?? device;
    if (!targetDevice) {
      setOpen(false);
      if (onRequireDevice) {
        onRequireDevice((nextDev) => {
          if (input instanceof File) setOpen(true);
          void cast(name, input, nextDev);
        }, name);
      } else {
        onSelectDevice();
      }
      return;
    }
    if (busy) return;
    setBusy(name);
    setError("");
    try {
      const progressive = input instanceof File && input.size > DIRECT_UPLOAD_LIMIT;
      const controller = new AbortController();
      transfer.current = controller;
      const start = async (source: LocalSource) => {
        if (!progressive) setProgress(null);
        const status = await remoteApi.castLocal({
          ...source,
          device_target: targetDevice.location,
          fit_portrait: fitPortrait,
        });
        if (controller.signal.aborted) return;
        setPlaying(true);
        onCastSuccess(status, !progressive);
      };
      if (input instanceof File) {
        if (input.size === 0 || input.size > 20 * 1024 ** 3) {
          throw new Error("文件为空或超过 20 GB，请将大文件放入电脑片库");
        }
        setProgress({ loaded: 0, speed: 0, size: input.size });
        const result = await uploadAndCastLocal(
          remoteApi.getBaseUrl(),
          input,
          controller,
          (loaded, speed) => setProgress({ loaded, speed, size: input.size }),
          start,
          (select) => {
            choose.current = select;
          },
          (ready) => {
            setTailReady(ready);
            onToast(ready ? "剩余部分已上传，可以锁屏继续观看" : "正在补传之前的内容，请保持亮屏");
          },
        );
        if (controller.signal.aborted) return;
        if (progressive && result === "complete") onToast("完整视频已上传，可以锁屏或关闭页面");
      } else {
        await start(input);
      }
      setOpen(false);
    } catch (err) {
      if (transfer.current?.signal.reason !== "cancel") {
        setError(err instanceof Error ? err.message : "投屏失败，请重试");
        setOpen(true);
      }
    } finally {
      transfer.current?.abort();
      transfer.current = null;
      choose.current = null;
      setTailReady(false);
      setGoal(null);
      setChanging(false);
      setPlaying(false);
      setBusy("");
      setProgress(null);
    }
  }

  return (
    <>
      <Button
        type="button"
        variant="outline"
        aria-label={triggerProgress ? `本地投屏（${triggerProgress}）` : "本地投屏"}
        title="本地投屏"
        className="relative h-9 w-full shrink-0 justify-between gap-2 rounded-lg px-3 text-xs md:h-9.5 md:w-auto md:justify-center md:gap-1.5 md:px-3.5"
        onClick={() => {
          setError("");
          setTouchView("hub");
          setOpen(true);
        }}
      >
        <span className="flex min-w-0 items-center gap-1.5">
          <FolderOpen className="size-4 shrink-0" />
          <span className="truncate md:hidden">本地投屏 · 电脑片库</span>
          <span className="hidden md:inline">{triggerProgress || "本地投屏"}</span>
        </span>
        {triggerProgress ? (
          <span className="shrink-0 rounded-full bg-primary px-1.5 text-[10px] font-semibold leading-4 tabular-nums text-primary-foreground md:hidden">
            {triggerProgress}
          </span>
        ) : (
          <ChevronRight className="size-3.5 shrink-0 text-muted-foreground md:hidden" />
        )}
      </Button>

      <ResponsiveModal
        open={open}
        onOpenChange={(value) => {
          if (!busy || playing) setOpen(value);
        }}
        title={
          <>
            <Cast className="size-4" />
            本地投屏
          </>
        }
        description={
          device
            ? `投到 ${device.name}`
            : isTouch
              ? "选择视频即可投屏到电视"
              : "可先浏览电脑片库，投屏前请选择设备"
        }
        desktopClassName="flex max-h-[85dvh] max-w-xl flex-col overflow-y-auto [scrollbar-gutter:stable]"
        mobileClassName="overflow-y-auto [scrollbar-gutter:stable]"
      >
        {!device && !busy && (
          <Button
            type="button"
            variant="secondary"
            className={cn("w-full justify-center", isTouch ? "h-11 text-sm" : "h-9")}
            onClick={selectDevice}
          >
            <Tv2 className="size-4" />
            选择投屏设备
          </Button>
        )}

        <input
          ref={picker}
          type="file"
          accept="video/*,audio/*,.mp4,.mov,.mkv,.m4v,.m2ts,.ts,.flac,.opus"
          className="hidden"
          aria-label="选择本机文件"
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) void cast(file.name, file);
          }}
        />

        {busy ? (
          <UploadProgressCard
            busy={busy}
            progress={progress}
            label={label}
            large={large}
            playing={playing}
            goal={goal}
            changing={changing}
            tailReady={tailReady}
            isTouch={isTouch}
            onCancel={() => transfer.current?.abort("cancel")}
            onDetach={() => {
              transfer.current?.abort("detach");
              setOpen(false);
            }}
            onChangeGoal={(next) => void changeGoal(next)}
            onCollapse={() => setOpen(false)}
          />
        ) : isTouch ? (
          touchView === "library" ? (
            <MediaLibrary
              isTouch
              onBack={() => setTouchView("hub")}
              onCast={(entry) => void cast(entry.name, { library_id: entry.id })}
            />
          ) : (
            <div className="space-y-3">
              <div className="grid gap-3 sm:grid-cols-2">
                <button
                  type="button"
                  onClick={() => picker.current?.click()}
                  className="flex min-h-22 w-full cursor-pointer items-center gap-3.5 rounded-2xl border border-border bg-card p-4 text-left transition-colors active:bg-muted/80 hover:bg-muted/50"
                >
                  <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-primary text-primary-foreground">
                    <FileUp className="size-5" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm font-semibold text-foreground">投本机视频</span>
                    <span className="mt-1 block text-xs leading-4 text-muted-foreground">
                      从相册或文件选取，边传边播
                    </span>
                  </span>
                  <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
                </button>

                <button
                  type="button"
                  onClick={() => setTouchView("library")}
                  className="flex min-h-22 w-full cursor-pointer items-center gap-3.5 rounded-2xl border border-border bg-card p-4 text-left transition-colors active:bg-muted/80 hover:bg-muted/50"
                >
                  <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-secondary text-secondary-foreground">
                    <HardDrive className="size-5" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm font-semibold text-foreground">浏览电脑片库</span>
                    <span className="mt-1 block text-xs leading-4 text-muted-foreground">
                      直接投屏电脑共享的音视频
                    </span>
                  </span>
                  <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
                </button>
              </div>

              <div className="rounded-xl border border-border/70 bg-muted/20">
                <button
                  type="button"
                  aria-expanded={advancedOpen}
                  onClick={() => setAdvancedOpen((prev) => !prev)}
                  className="flex h-10 w-full cursor-pointer items-center justify-between px-3.5 text-xs font-medium text-muted-foreground"
                >
                  <span>高级选项</span>
                  <ChevronDown
                    className={cn(
                      "size-4 transition-transform duration-150",
                      advancedOpen && "rotate-180",
                    )}
                  />
                </button>
                {advancedOpen && (
                  <div className="border-t border-border/60 px-3.5 py-3">
                    <label className="flex cursor-pointer items-start gap-2.5 text-xs">
                      <input
                        type="checkbox"
                        checked={fitPortrait}
                        className="mt-0.5 size-4 shrink-0 accent-foreground"
                        onChange={(event) => setFitPortrait(event.target.checked)}
                      />
                      <span className="space-y-0.5">
                        <span className="block font-medium text-foreground">自动适配电视</span>
                        <span className="block text-muted-foreground">
                          竖屏画面居中，并按需兼容转换视频格式
                        </span>
                      </span>
                    </label>
                  </div>
                )}
              </div>
            </div>
          )
        ) : (
          <>
            <button
              type="button"
              onClick={() => picker.current?.click()}
              className="flex w-full cursor-pointer items-center gap-3 rounded-xl border border-border p-3 text-left transition-colors hover:bg-muted/60"
            >
              <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground">
                <FileUp className="size-5" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-medium text-foreground">选择本机文件</span>
                <span className="mt-0.5 block text-xs text-muted-foreground">
                  大文件边传边播。网关临时保存最多 7 天，系统可能提前清理。
                </span>
              </span>
              <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
            </button>

            <label className="mt-3 flex cursor-pointer items-center gap-2 text-xs text-muted-foreground">
              <input
                type="checkbox"
                checked={fitPortrait}
                className="size-4 accent-foreground"
                onChange={(event) => setFitPortrait(event.target.checked)}
              />
              自动适配电视，竖屏居中，按需转换 MOV 和 HEVC 视频
            </label>

            {open && <MediaLibrary onCast={(entry) => void cast(entry.name, { library_id: entry.id })} />}
          </>
        )}

        {error && (
          <p role="alert" className="mt-2 text-xs text-destructive">
            {error}
          </p>
        )}
      </ResponsiveModal>
    </>
  );
}
