import { useCallback, useEffect, useState } from "react";
import type { ThemeMode } from "@sniffcast/shared";
import {
  applyTheme,
  loadLocalTheme,
  saveLocalTheme,
  subscribeSystemTheme,
} from "@sniffcast/ui/theme";

export function useRemoteTheme() {
  const [themeMode, setThemeMode] = useState(loadLocalTheme);

  useEffect(() => {
    applyTheme(themeMode);
    return subscribeSystemTheme(() => themeMode);
  }, [themeMode]);

  const setTheme = useCallback((mode: ThemeMode) => {
    setThemeMode(mode);
    saveLocalTheme(mode);
  }, []);

  return { themeMode, setTheme };
}
