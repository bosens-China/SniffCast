import type { CatalogCard } from "@sniffcast/shared";

export type SmartInputIntent = "empty" | "url" | "search";

const SCHEME_RE = /^(?:https?:\/\/|magnet:\?)/i;
const COMMON_TLDS = new Set([
  "com",
  "net",
  "org",
  "tv",
  "cc",
  "io",
  "cn",
  "me",
  "site",
  "xyz",
  "vip",
  "pro",
  "top",
  "app",
  "dev",
  "be",
  "gg",
  "co",
  "uk",
  "jp",
  "hk",
  "tw",
  "info",
  "live",
  "video",
  "movie",
  "watch",
]);
const BARE_URL_RE =
  /^(www\.)?[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*\.([a-z]{2,10})(?::\d{2,5})?(\/[^\s]*)?$/i;

/** Classify smart bar text into empty, direct link (URL/magnet), or catalog keyword search. */
export function classifySmartInput(raw: string): SmartInputIntent {
  const trimmed = raw.trim();
  if (!trimmed) return "empty";
  if (SCHEME_RE.test(trimmed)) return "url";
  if (!/\s/.test(trimmed)) {
    const match = BARE_URL_RE.exec(trimmed);
    if (match) {
      const hasWww = Boolean(match[1]);
      const tld = match[2].toLowerCase();
      const hasPath = Boolean(match[3]);
      if (hasWww || hasPath || COMMON_TLDS.has(tld)) {
        return "url";
      }
    }
  }
  return "search";
}

/** Ensure bare domain URLs receive an https:// prefix before sending to SniffManager. */
export function normalizeDirectInput(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return "";
  if (SCHEME_RE.test(trimmed)) return trimmed;
  if (classifySmartInput(trimmed) === "url") {
    return `https://${trimmed}`;
  }
  return trimmed;
}

/** Merge paginated catalog cards without duplicates while preserving order. */
export function appendUniqueCards(
  existing: CatalogCard[],
  incoming: CatalogCard[]
): CatalogCard[] {
  if (incoming.length === 0) return existing;
  const seen = new Set(existing.map((item) => item.id));
  const merged = [...existing];
  for (const item of incoming) {
    if (!seen.has(item.id)) {
      seen.add(item.id);
      merged.push(item);
    }
  }
  return merged;
}
