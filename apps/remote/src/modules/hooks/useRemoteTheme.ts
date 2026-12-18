import { useCallback, useEffect, useState } from "react";
import type { ThemeMode } from "@sniffcast/shared";
import {
  applyTheme,
  loadLocalTheme,
  resolveIsDark,
  saveLocalTheme,
  subscribeSystemTheme,
} from "@sniffcast/ui/theme";
import { syncThemeColorMeta } from "@/modules/pwa/helpers";

function syncCurrentThemeColor(mode: ThemeMode): void {
  const prefersDark =
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-color-scheme: dark)").matches;
  syncThemeColorMeta(resolveIsDark(mode, prefersDark) ? "dark" : "light");
}

export function useRemoteTheme() {
  const [themeMode, setThemeMode] = useState(loadLocalTheme);

  useEffect(() => {
    applyTheme(themeMode);
    syncCurrentThemeColor(themeMode);
    const unsubscribeTheme = subscribeSystemTheme(() => themeMode);
    const mq =
      typeof window !== "undefined" && typeof window.matchMedia === "function"
        ? window.matchMedia("(prefers-color-scheme: dark)")
        : null;
    const handleSystemChange = () => {
      if (themeMode === "system") {
        syncCurrentThemeColor("system");
      }
    };
    mq?.addEventListener("change", handleSystemChange);
    return () => {
      unsubscribeTheme();
      mq?.removeEventListener("change", handleSystemChange);
    };
  }, [themeMode]);

  const setTheme = useCallback((mode: ThemeMode) => {
    setThemeMode(mode);
    saveLocalTheme(mode);
  }, []);

  return { themeMode, setTheme };
}
