import type { ThemeMode } from "@sniffcast/shared";

const STORAGE_KEY = "sniffcast_theme";

export function applyTheme(mode: ThemeMode): void {
  const root = document.documentElement;
  const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
  const isDark = mode === "dark" || (mode === "system" && prefersDark);
  root.classList.toggle("dark", isDark);
}

export async function loadSavedTheme(): Promise<ThemeMode> {
  try {
    if (typeof chrome !== "undefined" && chrome.storage?.local) {
      const res = await chrome.storage.local.get(STORAGE_KEY);
      const val = res[STORAGE_KEY];
      if (val === "light" || val === "dark" || val === "system") {
        return val;
      }
    }
  } catch {
    // fallback
  }
  const ls = localStorage.getItem(STORAGE_KEY);
  if (ls === "light" || ls === "dark" || ls === "system") {
    return ls;
  }
  return "system";
}

export async function saveTheme(mode: ThemeMode): Promise<void> {
  applyTheme(mode);
  localStorage.setItem(STORAGE_KEY, mode);
  try {
    if (typeof chrome !== "undefined" && chrome.storage?.local) {
      await chrome.storage.local.set({ [STORAGE_KEY]: mode });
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
