import { useEffect, useRef, useState } from "react";
import type { FloatingRemotePayload } from "@sniffcast/shared";

export const VIEWPORT_MARGIN = 12;

export interface FloatingRemoteStore {
  getSnapshot: () => FloatingRemotePayload | null;
  subscribe: (listener: () => void) => () => void;
}

export interface MutableFloatingRemoteStore extends FloatingRemoteStore {
  setState: (next: FloatingRemotePayload | null) => void;
  patchState: (patch: Partial<FloatingRemotePayload>) => void;
}

export function createFloatingRemoteStore(
  initial: FloatingRemotePayload | null = null
): MutableFloatingRemoteStore {
  let current = initial;
  const listeners = new Set<() => void>();

  const emit = () => {
    for (const listener of listeners) {
      listener();
    }
  };

  return {
    getSnapshot: () => current,
    subscribe: (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    setState: (next) => {
      current = next;
      emit();
    },
    patchState: (patch) => {
      if (!current) return;
      current = { ...current, ...patch };
      emit();
    },
  };
}

export type BadgeKind = "playing" | "paused" | "buffering" | "offline" | "idle";

export interface PlaybackBadgeInfo {
  label: string;
  kind: BadgeKind;
  badgeVariant: "destructive" | "secondary";
  dotClass: string;
}

export function resolvePlaybackBadge(
  transportState: string | undefined,
  gatewayOnline: boolean
): PlaybackBadgeInfo {
  if (!gatewayOnline) {
    return {
      label: "网关离线",
      kind: "offline",
      badgeVariant: "destructive",
      dotClass: "bg-destructive",
    };
  }
  switch (transportState) {
    case "PLAYING":
      return {
        label: "播放中",
        kind: "playing",
        badgeVariant: "secondary",
        dotClass: "bg-emerald-500 animate-pulse",
      };
    case "PAUSED_PLAYBACK":
      return {
        label: "已暂停",
        kind: "paused",
        badgeVariant: "secondary",
        dotClass: "bg-amber-500",
      };
    case "TRANSITIONING":
      return {
        label: "缓冲中",
        kind: "buffering",
        badgeVariant: "secondary",
        dotClass: "bg-amber-500 animate-pulse",
      };
    default:
      return {
        label: "已投屏",
        kind: "idle",
        badgeVariant: "secondary",
        dotClass: "bg-muted-foreground",
      };
  }
}

export function clampPosition(
  x: number,
  y: number,
  width: number,
  height: number
): { x: number; y: number } {
  const maxX = Math.max(
    VIEWPORT_MARGIN,
    window.innerWidth - width - VIEWPORT_MARGIN
  );
  const maxY = Math.max(
    VIEWPORT_MARGIN,
    window.innerHeight - height - VIEWPORT_MARGIN
  );
  return {
    x: Math.min(Math.max(VIEWPORT_MARGIN, x), maxX),
    y: Math.min(Math.max(VIEWPORT_MARGIN, y), maxY),
  };
}

export function useSliderDrag(
  disabled: boolean,
  onCommit: (value: number) => void
) {
  const [dragValue, setDragValue] = useState<number | null>(null);
  const draggingRef = useRef(false);
  const valueRef = useRef<number | null>(null);
  const cleanupRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    return () => {
      cleanupRef.current?.();
    };
  }, []);

  const handlePointerDown = () => {
    if (disabled) return;
    cleanupRef.current?.();
    draggingRef.current = true;
    valueRef.current = null;

    const finish = () => {
      window.removeEventListener("pointerup", finish);
      window.removeEventListener("pointercancel", finish);
      cleanupRef.current = null;
      const committed = valueRef.current;
      draggingRef.current = false;
      valueRef.current = null;
      setDragValue(null);
      if (committed !== null && Number.isFinite(committed)) {
        onCommit(committed);
      }
    };

    window.addEventListener("pointerup", finish, { once: true });
    window.addEventListener("pointercancel", finish, { once: true });
    cleanupRef.current = () => {
      window.removeEventListener("pointerup", finish);
      window.removeEventListener("pointercancel", finish);
    };
  };

  const handleValueChange = (values: number[]) => {
    const nextVal = values[0];
    if (nextVal === undefined || !Number.isFinite(nextVal)) return;
    if (draggingRef.current) {
      valueRef.current = nextVal;
      setDragValue(nextVal);
    } else {
      setDragValue(null);
      onCommit(nextVal);
    }
  };

  return { dragValue, handlePointerDown, handleValueChange };
}
