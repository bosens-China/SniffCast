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

export async function loadSavedTheme(): Promise<ThemeMode> {
  try {
    if (typeof chrome !== "undefined" && chrome.storage?.local) {
      const res = await chrome.storage.local.get(THEME_STORAGE_KEY);
      if (isThemeMode(res[THEME_STORAGE_KEY])) {
        return res[THEME_STORAGE_KEY];
      }
    }
  } catch {
    // fallback
  }
  const ls = localStorage.getItem(THEME_STORAGE_KEY);
  return isThemeMode(ls) ? ls : "system";
}

export async function saveTheme(mode: ThemeMode): Promise<void> {
  applyTheme(mode);
  localStorage.setItem(THEME_STORAGE_KEY, mode);
  try {
    if (typeof chrome !== "undefined" && chrome.storage?.local) {
      await chrome.storage.local.set({ [THEME_STORAGE_KEY]: mode });
    }
  } catch {
    // ignore outside extension context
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
