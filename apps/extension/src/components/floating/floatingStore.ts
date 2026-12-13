import { useEffect, useRef, useState, type ChangeEvent } from "react";
import type { FloatingRemotePayload, ThemeMode } from "@sniffcast/shared";

const THEME_STORAGE_KEY = "sniffcast_theme";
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

export function resolvePlaybackBadge(
  transportState: string | undefined,
  gatewayOnline: boolean
): { label: string; kind: BadgeKind } {
  if (!gatewayOnline) {
    return { label: "网关离线", kind: "offline" };
  }
  switch (transportState) {
    case "PLAYING":
      return { label: "播放中", kind: "playing" };
    case "PAUSED_PLAYBACK":
      return { label: "已暂停", kind: "paused" };
    case "TRANSITIONING":
      return { label: "缓冲中", kind: "buffering" };
    default:
      return { label: "已投屏", kind: "idle" };
  }
}

function parseThemeMode(val: unknown): ThemeMode {
  if (val === "light" || val === "dark" || val === "system") {
    return val;
  }
  return "system";
}

export function useResolvedDarkTheme(): boolean {
  const [mode, setMode] = useState<ThemeMode>("system");
  const [prefersDark, setPrefersDark] = useState<boolean>(() =>
    typeof window !== "undefined"
      ? window.matchMedia("(prefers-color-scheme: dark)").matches
      : false
  );

  useEffect(() => {
    let active = true;

    const loadInitialTheme = async () => {
      try {
        if (typeof chrome !== "undefined" && chrome.storage?.local) {
          const result = await chrome.storage.local.get(THEME_STORAGE_KEY);
          if (active) {
            setMode(parseThemeMode(result[THEME_STORAGE_KEY]));
          }
        }
      } catch {
        // Ignore storage read errors in restricted contexts
      }
    };

    void loadInitialTheme();

    const handleStorageChange = (
      changes: Record<string, chrome.storage.StorageChange>,
      areaName: string
    ) => {
      if (areaName !== "local") return;
      if (THEME_STORAGE_KEY in changes) {
        setMode(parseThemeMode(changes[THEME_STORAGE_KEY]?.newValue));
      }
    };

    try {
      chrome.storage?.onChanged?.addListener(handleStorageChange);
    } catch {
      // ignore
    }

    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const handleMediaChange = (ev: MediaQueryListEvent) => {
      setPrefersDark(ev.matches);
    };
    mq.addEventListener("change", handleMediaChange);

    return () => {
      active = false;
      try {
        chrome.storage?.onChanged?.removeListener(handleStorageChange);
      } catch {
        // ignore
      }
      mq.removeEventListener("change", handleMediaChange);
    };
  }, []);

  return mode === "dark" || (mode === "system" && prefersDark);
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

  const handleChange = (e: ChangeEvent<HTMLInputElement>) => {
    const nextVal = Number(e.target.value);
    if (!Number.isFinite(nextVal)) return;
    if (draggingRef.current) {
      valueRef.current = nextVal;
      setDragValue(nextVal);
    } else {
      setDragValue(null);
      onCommit(nextVal);
    }
  };

  return { dragValue, handlePointerDown, handleChange };
}
