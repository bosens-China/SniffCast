import { useCallback, useEffect, useRef, useState } from "react";
import type { ThemeMode } from "@sniffcast/shared";
import {
  applyTheme,
  loadSavedTheme,
  saveTheme,
  subscribeSystemTheme,
} from "@/lib/theme";

export function useRemoteTheme() {
  const [themeMode, setThemeMode] = useState<ThemeMode>("system");
  const themeRef = useRef<ThemeMode>("system");

  useEffect(() => {
    let mounted = true;
    void loadSavedTheme().then((saved) => {
      if (!mounted) return;
      themeRef.current = saved;
      setThemeMode(saved);
      applyTheme(saved);
    });
    const unsub = subscribeSystemTheme(() => themeRef.current);
    return () => {
      mounted = false;
      unsub();
    };
  }, []);

  const setTheme = useCallback((mode: ThemeMode) => {
    themeRef.current = mode;
    setThemeMode(mode);
    void saveTheme(mode);
  }, []);

  return { themeMode, setTheme };
}
