import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type CSSProperties,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { ChevronUp, GripVertical, Pause, Play } from "lucide-react";
import {
  formatDuration,
  type FloatingRemotePayload,
  type RemoteCommandType,
} from "@sniffcast/shared";
import { FloatingRemoteCard } from "./FloatingRemoteCard";
import {
  clampPosition,
  createFloatingRemoteStore,
  resolvePlaybackBadge,
  useResolvedDarkTheme,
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
  const isDark = useResolvedDarkTheme();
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
    state?.status && Number.isFinite(state.status.duration) && state.status.duration > 0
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

      try {
        if (typeof chrome === "undefined" || !chrome.runtime?.sendMessage) {
          return;
        }
        chrome.runtime.sendMessage(
          { type: "GET_FLOATING_REMOTE_STATE" },
          (resp) => {
            void chrome.runtime.lastError;
            if (
              resp?.ok &&
              resp.data &&
              typeof resp.data === "object" &&
              "visible" in resp.data &&
              "expanded" in resp.data &&
              "gatewayOnline" in resp.data
            ) {
              lastPushAtRef.current = Date.now();
              onSyncState?.(resp.data as FloatingRemotePayload);
            }
          }
        );
      } catch {
        // Ignore if extension context has been invalidated
      }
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
  const tvName = status.device?.name || "雷鸟电视";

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
  const seekPercent =
    duration > 0 ? Math.min(100, Math.max(0, (displayPos / duration) * 100)) : 0;

  const liveVol =
    Number.isFinite(status.volume) && status.volume >= 0
      ? Math.min(100, Math.round(status.volume))
      : 0;
  const displayVol =
    volSlider.dragValue !== null ? volSlider.dragValue : liveVol;
  const muted = Boolean(status.muted);
  const volumeFillPercent = muted ? 0 : displayVol;

  const handleDragPointerDown = (e: ReactPointerEvent<HTMLElement>) => {
    if (e.button !== 0) return;
    const target = e.target as HTMLElement | null;
    if (target?.closest("button, input, [data-no-drag='true']")) return;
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

  const shellStyle: CSSProperties = pos
    ? { left: `${Math.round(pos.x)}px`, top: `${Math.round(pos.y)}px` }
    : { right: "20px", bottom: "20px" };

  return (
    <div className={isDark ? "sc-root dark" : "sc-root"}>
      <div className="sc-overlay-root">
        <div
          ref={shellRef}
          className={
            isDragging ? "sc-floating-shell is-dragging" : "sc-floating-shell"
          }
          style={shellStyle}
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
              controlsDisabled={controlsDisabled}
              duration={duration}
              displayPos={displayPos}
              dragSeek={seekSlider.dragValue}
              seekPercent={seekPercent}
              displayVol={displayVol}
              muted={muted}
              volumeFillPercent={volumeFillPercent}
              onCommand={onCommand}
              onSetUi={onSetUi}
              onDragPointerDown={handleDragPointerDown}
              onDragPointerMove={handleDragPointerMove}
              onDragPointerEnd={handleDragPointerEnd}
              onSeekPointerDown={seekSlider.handlePointerDown}
              onSeekChange={seekSlider.handleChange}
              onVolumePointerDown={volSlider.handlePointerDown}
              onVolumeChange={volSlider.handleChange}
            />
          ) : (
            <div
              className="sc-pill"
              onPointerDown={handleDragPointerDown}
              onPointerMove={handleDragPointerMove}
              onPointerUp={handleDragPointerEnd}
              onPointerCancel={handleDragPointerEnd}
              title={`${tvName} · ${media.title}（按住拖动）`}
            >
              <span className="sc-pill-status">
                <span className="sc-grip" aria-hidden="true">
                  <GripVertical size={12} strokeWidth={2} />
                </span>
                <span className={`sc-dot ${badge.kind}`} />
                <span className="sc-pill-time">
                  {formatDuration(displayPos)}
                </span>
              </span>

              <span className="sc-pill-divider" aria-hidden="true" />

              <button
                type="button"
                className="sc-btn sc-pill-play-btn"
                disabled={controlsDisabled}
                onClick={() => onCommand(isPlaying ? "pause" : "play")}
                title={isPlaying ? "暂停" : "播放"}
                aria-label={isPlaying ? "暂停" : "播放"}
                data-no-drag="true"
              >
                {isPlaying ? (
                  <Pause size={13} strokeWidth={2.5} fill="currentColor" />
                ) : (
                  <Play
                    size={13}
                    strokeWidth={2.5}
                    fill="currentColor"
                    style={{ marginLeft: "1px" }}
                  />
                )}
              </button>

              <button
                type="button"
                className="sc-btn sc-pill-expand-btn"
                onClick={() => onSetUi({ expanded: true })}
                title="展开悬浮遥控器"
                aria-label="展开"
                data-no-drag="true"
              >
                <ChevronUp size={13} strokeWidth={2.3} />
                <span>展开</span>
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
