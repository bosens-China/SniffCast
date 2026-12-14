import { isThemeMode, type ThemeMode } from "@sniffcast/shared";

export const THEME_STORAGE_KEY = "sniffcast_theme";

export function parseThemeMode(val: unknown): ThemeMode {
  return isThemeMode(val) ? val : "system";
}

export function resolveIsDark(mode: ThemeMode, prefersDark: boolean): boolean {
  return mode === "dark" || (mode === "system" && prefersDark);
}

export function applyTheme(mode: ThemeMode): void {
  const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.classList.toggle("dark", resolveIsDark(mode, prefersDark));
}

export function loadLocalTheme(): ThemeMode {
  try {
    return parseThemeMode(localStorage.getItem(THEME_STORAGE_KEY));
  } catch {
    return "system";
  }
}

export function saveLocalTheme(mode: ThemeMode): void {
  try {
    localStorage.setItem(THEME_STORAGE_KEY, mode);
  } catch {
    // Keep the current theme usable when the browser blocks local storage.
  }
}

export function subscribeSystemTheme(getMode: () => ThemeMode): () => void {
  const mq = window.matchMedia("(prefers-color-scheme: dark)");
  const handler = () => {
    if (getMode() === "system") {
      applyTheme("system");
    }
  };
  mq.addEventListener("change", handler);
  return () => mq.removeEventListener("change", handler);
}
