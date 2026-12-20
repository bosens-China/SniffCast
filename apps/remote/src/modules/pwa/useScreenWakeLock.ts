import { useCallback, useEffect, useRef, useState } from "react";

const DEFAULT_WAKE_LOCK_STORAGE_KEY = "sniffcast_remote_wake_lock";

export interface ScreenWakeLockState {
  supported: boolean;
  active: boolean;
  enabled: boolean;
  toggle: () => Promise<boolean>;
  setEnabled: (next: boolean) => Promise<boolean>;
}

function isWakeLockSupported(): boolean {
  return (
    typeof window !== "undefined" &&
    Boolean(window.isSecureContext) &&
    typeof navigator !== "undefined" &&
    "wakeLock" in navigator
  );
}

function loadWakeLockPreference(storageKey: string): boolean {
  try {
    return localStorage.getItem(storageKey) === "1";
  } catch {
    return false;
  }
}

function saveWakeLockPreference(storageKey: string, enabled: boolean): void {
  try {
    localStorage.setItem(storageKey, enabled ? "1" : "0");
  } catch {
    // Ignore storage failures in restricted browsing contexts
  }
}

export function useScreenWakeLock(
  storageKey = DEFAULT_WAKE_LOCK_STORAGE_KEY
): ScreenWakeLockState {
  const supported = isWakeLockSupported();
  const [enabled, setEnabledState] = useState(() =>
    supported ? loadWakeLockPreference(storageKey) : false
  );
  const [active, setActive] = useState(false);

  const enabledRef = useRef(enabled);
  const sentinelRef = useRef<WakeLockSentinel | null>(null);

  const release = useCallback(async () => {
    const current = sentinelRef.current;
    sentinelRef.current = null;
    setActive(false);
    if (current && !current.released) {
      try {
        await current.release();
      } catch {
        // Ignore already-released sentinel errors
      }
    }
  }, []);

  const acquire = useCallback(async () => {
    if (
      !supported ||
      typeof document === "undefined" ||
      document.visibilityState !== "visible"
    ) {
      return false;
    }
    if (sentinelRef.current && !sentinelRef.current.released) {
      setActive(true);
      return true;
    }
    try {
      const sentinel = await navigator.wakeLock.request("screen");
      if (!enabledRef.current || document.visibilityState !== "visible" ||
        (sentinelRef.current && !sentinelRef.current.released)) {
        try {
          await sentinel.release();
        } catch {
          // Ignore release failure
        }
        return false;
      }
      sentinelRef.current = sentinel;
      setActive(true);
      sentinel.addEventListener("release", () => {
        if (sentinelRef.current === sentinel) {
          sentinelRef.current = null;
          setActive(false);
        }
      });
      return true;
    } catch {
      setActive(false);
      return false;
    }
  }, [supported]);

  const setEnabled = useCallback(
    async (next: boolean) => {
      if (!supported) return false;
      enabledRef.current = next;
      setEnabledState(next);
      saveWakeLockPreference(storageKey, next);
      if (next) {
        const acquired = await acquire();
        if (!acquired) {
          enabledRef.current = false;
          setEnabledState(false);
          saveWakeLockPreference(storageKey, false);
        }
        return acquired;
      }
      await release();
      return false;
    },
    [supported, storageKey, acquire, release]
  );

  const toggle = useCallback(
    () => setEnabled(!sentinelRef.current || sentinelRef.current.released),
    [setEnabled]
  );

  useEffect(() => {
    enabledRef.current = enabled;
    return () => { enabledRef.current = false; };
  }, [enabled]);

  useEffect(() => {
    if (!supported || typeof document === "undefined") return;

    if (enabledRef.current && document.visibilityState === "visible") {
      void acquire();
    }

    const handleVisibilityChange = () => {
      if (document.visibilityState === "visible" && enabledRef.current) {
        void acquire();
      }
    };

    document.addEventListener("visibilitychange", handleVisibilityChange);
    return () => {
      document.removeEventListener("visibilitychange", handleVisibilityChange);
      void release();
    };
  }, [supported, acquire, release]);

  return {
    supported,
    active,
    enabled,
    toggle,
    setEnabled,
  };
}
