import type { RemoteSection } from "../layout/types";

export const THEME_COLOR_LIGHT = "#ffffff";
export const THEME_COLOR_DARK = "#09090b";

const VALID_SECTIONS = new Set<RemoteSection>(["discover", "sniff", "history"]);
const LAUNCH_INTENT_PARAMS = ["section", "url", "text", "title"] as const;
const LINK_PATTERN =
  /(?:magnet:\?[^\s"'<>，。！？；：（）【】「」《》、]+|https?:\/\/[^\s"'<>，。！？；：（）【】「」《》、]+)/i;
const TRAILING_PUNCTUATION = /[.,;:!?。，！？；：」》'"`]+$/;

export interface LaunchIntent {
  section?: RemoteSection;
  sniffUrl?: string;
  searchQuery?: string;
}

function cleanExtractedLink(raw: string): string {
  let cleaned = raw.trim().replace(TRAILING_PUNCTUATION, "");
  while (cleaned.endsWith(")") || cleaned.endsWith("]") || cleaned.endsWith("】")) {
    const closeChar = cleaned.slice(-1);
    const openChar = closeChar === ")" ? "(" : closeChar === "]" ? "[" : "【";
    const openCount = cleaned.split(openChar).length - 1;
    const closeCount = cleaned.split(closeChar).length - 1;
    if (closeCount > openCount) {
      cleaned = cleaned.slice(0, -1).replace(TRAILING_PUNCTUATION, "");
    } else {
      break;
    }
  }
  return cleaned;
}

function extractLink(value: string | null): string | null {
  if (!value) return null;
  const trimmed = value.trim();
  if (!trimmed) return null;
  const match = LINK_PATTERN.exec(trimmed);
  if (!match) return null;
  const cleaned = cleanExtractedLink(match[0]);
  return cleaned || null;
}

function parseSection(value: string | null): RemoteSection | undefined {
  if (!value) return undefined;
  const normalized = value.trim().toLowerCase() as RemoteSection;
  return VALID_SECTIONS.has(normalized) ? normalized : undefined;
}

export function parseLaunchIntent(search: string): LaunchIntent {
  const raw = search.startsWith("?") ? search.slice(1) : search;
  if (!raw.trim()) return {};

  const params = new URLSearchParams(raw);
  const explicitSection = parseSection(params.get("section"));
  const urlParam = params.get("url")?.trim() ?? "";
  const textParam = params.get("text")?.trim() ?? "";
  const titleParam = params.get("title")?.trim() ?? "";

  const sniffUrl =
    extractLink(urlParam) ??
    extractLink(textParam) ??
    extractLink(titleParam);

  if (sniffUrl) {
    return {
      section: explicitSection ?? "sniff",
      sniffUrl,
    };
  }

  const plainQuery = textParam || titleParam;
  if (plainQuery) {
    return {
      section: explicitSection ?? "discover",
      searchQuery: plainQuery,
    };
  }

  if (explicitSection) {
    return { section: explicitSection };
  }

  return {};
}

export function clearLaunchIntentFromUrl(): void {
  if (typeof window === "undefined") return;
  try {
    const current = new URL(window.location.href);
    let mutated = false;
    for (const key of LAUNCH_INTENT_PARAMS) {
      if (current.searchParams.has(key)) {
        current.searchParams.delete(key);
        mutated = true;
      }
    }
    if (!mutated) return;
    const nextSearch = current.searchParams.toString();
    const nextUrl = `${current.pathname}${nextSearch ? `?${nextSearch}` : ""}${current.hash}`;
    window.history.replaceState(window.history.state, "", nextUrl);
  } catch {
    // Ignore history API restrictions in embedded/sandboxed views
  }
}

export function syncThemeColorMeta(resolvedTheme: "light" | "dark"): void {
  if (typeof document === "undefined") return;
  const color = resolvedTheme === "dark" ? THEME_COLOR_DARK : THEME_COLOR_LIGHT;
  let meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
  if (!meta) {
    meta = document.createElement("meta");
    meta.name = "theme-color";
    document.head?.appendChild(meta);
  }
  if (meta.content !== color) {
    meta.content = color;
  }
}

export function isStandaloneDisplayMode(): boolean {
  if (typeof window === "undefined") return false;
  const nav = window.navigator as Navigator & { standalone?: boolean };
  if (nav.standalone === true) return true;
  if (typeof window.matchMedia !== "function") return false;
  return (
    window.matchMedia("(display-mode: standalone)").matches ||
    window.matchMedia("(display-mode: fullscreen)").matches
  );
}

export function isIosMobileDevice(): boolean {
  if (typeof navigator === "undefined") return false;
  const ua = navigator.userAgent || "";
  if (/iPad|iPhone|iPod/i.test(ua)) return true;
  return navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1;
}

export function triggerHaptic(durationMs = 12): void {
  if (typeof window === "undefined" || !window.isSecureContext) return;
  if (typeof navigator === "undefined" || typeof navigator.vibrate !== "function") {
    return;
  }
  try {
    navigator.vibrate(durationMs);
  } catch {
    // Best-effort haptic feedback
  }
}

export function canReadClipboard(): boolean {
  if (typeof window === "undefined" || !window.isSecureContext) return false;
  return (
    typeof navigator !== "undefined" &&
    typeof navigator.clipboard?.readText === "function"
  );
}

export async function readClipboardText(): Promise<string> {
  if (!canReadClipboard()) return "";
  try {
    return await navigator.clipboard.readText();
  } catch {
    return "";
  }
}

export function subscribePageWakeUp(onWakeUp: () => void): () => void {
  if (typeof window === "undefined" || typeof document === "undefined") {
    return () => {};
  }
  const handleWakeUp = () => {
    if (document.visibilityState === "hidden") return;
    onWakeUp();
  };
  document.addEventListener("visibilitychange", handleWakeUp);
  window.addEventListener("pageshow", handleWakeUp);
  window.addEventListener("online", handleWakeUp);
  return () => {
    document.removeEventListener("visibilitychange", handleWakeUp);
    window.removeEventListener("pageshow", handleWakeUp);
    window.removeEventListener("online", handleWakeUp);
  };
}
