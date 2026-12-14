import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { ChevronUp, GripVertical, Pause, Play } from "lucide-react";
import {
  formatDuration,
  type FloatingRemotePayload,
  type RemoteCommandType,
} from "@sniffcast/shared";
import { Button } from "@sniffcast/ui/button";
import { fireAndForget, sendMessage } from "@/lib/runtime/messaging";
import { cn } from "@sniffcast/ui/utils";
import { FloatingRemoteCard } from "./FloatingRemoteCard";
import {
  clampPosition,
  createFloatingRemoteStore,
  resolvePlaybackBadge,
  useSliderDrag,
  type FloatingRemoteStore,
  type MutableFloatingRemoteStore,
} from "./floatingStore";

export {
  createFloatingRemoteStore,
  type FloatingRemoteStore,
  type MutableFloatingRemoteStore,
};

export interface FloatingRemoteProps {
  store: FloatingRemoteStore;
  onCommand: (command: RemoteCommandType, value?: number | boolean) => void;
  onSetUi: (ui: { visible?: boolean; expanded?: boolean }) => void;
  onSyncState?: (payload: FloatingRemotePayload) => void;
}

export function FloatingRemote({
  store,
  onCommand,
  onSetUi,
  onSyncState,
}: FloatingRemoteProps) {
  const state = useSyncExternalStore(
    store.subscribe,
    store.getSnapshot,
    store.getSnapshot
  );
  const lastPushAtRef = useRef<number>(0);

  useEffect(() => {
    lastPushAtRef.current = Date.now();
    return store.subscribe(() => {
      lastPushAtRef.current = Date.now();
    });
  }, [store]);

  const shellRef = useRef<HTMLDivElement | null>(null);
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const dragRef = useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    originX: number;
    originY: number;
    width: number;
    height: number;
    moved: boolean;
  } | null>(null);

  const isVisible = Boolean(state?.visible && state?.status?.media?.title);
  const isExpanded = Boolean(state?.expanded);
  const controlsDisabled = !state?.gatewayOnline;
  const duration =
    state?.status &&
    Number.isFinite(state.status.duration) &&
    state.status.duration > 0
      ? Math.floor(state.status.duration)
      : 0;

  const seekSlider = useSliderDrag(controlsDisabled || duration <= 0, (val) =>
    onCommand("seek", Math.max(0, Math.floor(val)))
  );
  const volSlider = useSliderDrag(controlsDisabled, (val) =>
    onCommand("volume", Math.min(100, Math.max(0, Math.round(val))))
  );

  useEffect(() => {
    if (!isVisible) return;
    lastPushAtRef.current = Date.now();

    const pingIfStale = () => {
      if (document.visibilityState !== "visible") return;
      if (Date.now() - lastPushAtRef.current < 3200) return;

      fireAndForget(async () => {
        const data = await sendMessage("GET_FLOATING_REMOTE_STATE");
        if (data) {
          lastPushAtRef.current = Date.now();
          onSyncState?.(data);
        }
      });
    };

    const intervalId = window.setInterval(pingIfStale, 3500);
    const handleVisibilityChange = () => {
      if (document.visibilityState === "visible") {
        pingIfStale();
      }
    };
    document.addEventListener("visibilitychange", handleVisibilityChange);

    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, [isVisible, onSyncState]);

  useLayoutEffect(() => {
    if (!isVisible || !pos || !shellRef.current) return;
    const rect = shellRef.current.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const clamped = clampPosition(pos.x, pos.y, rect.width, rect.height);
    if (clamped.x !== pos.x || clamped.y !== pos.y) {
      setPos(clamped);
    }
  }, [isVisible, isExpanded, pos]);

  useEffect(() => {
    if (!isVisible || !pos) return;
    const handleResize = () => {
      const el = shellRef.current;
      if (!el) return;
      const rect = el.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      setPos((prev) => {
        if (!prev) return null;
        const next = clampPosition(prev.x, prev.y, rect.width, rect.height);
        return next.x === prev.x && next.y === prev.y ? prev : next;
      });
    };
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, [isVisible, pos]);

  if (!isVisible || !state?.status) {
    return null;
  }

  const { status, gatewayOnline } = state;
  const media = status.media;
  const isPlaying = status.transport_state === "PLAYING";
  const badge = resolvePlaybackBadge(status.transport_state, gatewayOnline);
  const tvName = status.device?.name || "智能电视";

  const livePos =
    Number.isFinite(status.position) && status.position >= 0
      ? Math.floor(status.position)
      : 0;
  const displayPos =
    seekSlider.dragValue !== null
      ? seekSlider.dragValue
      : duration > 0
        ? Math.min(livePos, duration)
        : livePos;

  const liveVol =
    Number.isFinite(status.volume) && status.volume >= 0
      ? Math.min(100, Math.round(status.volume))
      : 0;
  const displayVol =
    volSlider.dragValue !== null ? volSlider.dragValue : liveVol;
  const muted = Boolean(status.muted);
  const sliderVol =
    volSlider.dragValue !== null ? volSlider.dragValue : muted ? 0 : displayVol;

  const handleDragPointerDown = (e: ReactPointerEvent<HTMLElement>) => {
    if (e.button !== 0) return;
    const target = e.target as HTMLElement | null;
    if (
      target?.closest(
        "button, input, select, [role='slider'], [data-no-drag='true']"
      )
    ) {
      return;
    }
    const shell = shellRef.current;
    if (!shell) return;

    const rect = shell.getBoundingClientRect();
    dragRef.current = {
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      originX: rect.left,
      originY: rect.top,
      width: rect.width,
      height: rect.height,
      moved: false,
    };
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // ignore if capture fails
    }
  };

  const handleDragPointerMove = (e: ReactPointerEvent<HTMLElement>) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== e.pointerId) return;
    const dx = e.clientX - drag.startX;
    const dy = e.clientY - drag.startY;
    if (!drag.moved && Math.hypot(dx, dy) < 3) return;
    if (!drag.moved) {
      drag.moved = true;
      setIsDragging(true);
    }
    setPos(
      clampPosition(drag.originX + dx, drag.originY + dy, drag.width, drag.height)
    );
  };

  const handleDragPointerEnd = (e: ReactPointerEvent<HTMLElement>) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== e.pointerId) return;
    try {
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
    } catch {
      // ignore
    }
    dragRef.current = null;
    setIsDragging(false);
  };

  return (
    <div
      ref={shellRef}
      className={cn(
        "pointer-events-auto fixed select-none",
        pos ? "top-0 left-0" : "right-5 bottom-5"
      )}
      style={
        pos
          ? {
              transform: `translate3d(${Math.round(pos.x)}px, ${Math.round(pos.y)}px, 0)`,
            }
          : undefined
      }
      role="region"
      aria-label="SniffCast 电视悬浮遥控器"
    >
      {isExpanded ? (
        <FloatingRemoteCard
          status={status}
          gatewayOnline={gatewayOnline}
          tvName={tvName}
          badge={badge}
          isPlaying={isPlaying}
          isDragging={isDragging}
          controlsDisabled={controlsDisabled}
          duration={duration}
          displayPos={displayPos}
          dragSeek={seekSlider.dragValue}
          displayVol={displayVol}
          sliderVol={sliderVol}
          muted={muted}
          onCommand={onCommand}
          onSetUi={onSetUi}
          onDragPointerDown={handleDragPointerDown}
          onDragPointerMove={handleDragPointerMove}
          onDragPointerEnd={handleDragPointerEnd}
          onSeekPointerDown={seekSlider.handlePointerDown}
          onSeekValueChange={seekSlider.handleValueChange}
          onVolumePointerDown={volSlider.handlePointerDown}
          onVolumeValueChange={volSlider.handleValueChange}
        />
      ) : (
        <div
          className={cn(
            "inline-flex h-10 touch-none items-center gap-1.5 rounded-full border border-border bg-card/95 pr-1.5 pl-2.5 text-card-foreground shadow-xl backdrop-blur-xl",
            isDragging ? "cursor-grabbing" : "cursor-grab"
          )}
          onPointerDown={handleDragPointerDown}
          onPointerMove={handleDragPointerMove}
          onPointerUp={handleDragPointerEnd}
          onPointerCancel={handleDragPointerEnd}
          title={`${tvName} · ${media.title}（按住拖动）`}
        >
          <span className="inline-flex items-center gap-1.5 pr-0.5">
            <span
              className="inline-flex shrink-0 items-center text-muted-foreground/60"
              aria-hidden="true"
            >
              <GripVertical className="size-3" />
            </span>
            <span className={cn("size-2 shrink-0 rounded-full", badge.dotClass)} />
            <span className="text-xs leading-none font-semibold tracking-tight text-foreground tabular-nums">
              {formatDuration(displayPos)}
            </span>
          </span>

          <span className="h-4 w-px shrink-0 bg-border" aria-hidden="true" />

          <Button
            type="button"
            variant="default"
            size="icon-sm"
            className="size-7 rounded-full bg-primary text-primary-foreground shadow-sm hover:bg-primary/90"
            disabled={controlsDisabled}
            onClick={() => onCommand(isPlaying ? "pause" : "play")}
            title={isPlaying ? "暂停" : "播放"}
            aria-label={isPlaying ? "暂停" : "播放"}
            data-no-drag="true"
          >
            {isPlaying ? (
              <Pause className="size-3.5 fill-current" />
            ) : (
              <Play className="ml-px size-3.5 fill-current" />
            )}
          </Button>

          <Button
            type="button"
            variant="secondary"
            size="sm"
            className="h-7 gap-1 rounded-full px-2.5 text-[11px] font-semibold"
            onClick={() => onSetUi({ expanded: true })}
            title="展开悬浮遥控器"
            aria-label="展开"
            data-no-drag="true"
          >
            <ChevronUp className="size-3.5" />
            <span>展开</span>
          </Button>
        </div>
      )}
    </div>
  );
}
