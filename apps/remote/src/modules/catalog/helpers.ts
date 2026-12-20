import type {
  CatalogCard,
  CatalogFeedResponse,
  CatalogSearchResponse,
} from "@sniffcast/shared";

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

export interface FeedPageEntry {
  items: CatalogCard[];
  hasMore: boolean;
}

export interface FeedBucketState {
  items: CatalogCard[];
  page: number;
  totalPages: number;
  hasMore: boolean;
  loading: boolean;
  error: string | null;
  loaded: boolean;
  pages: Record<number, FeedPageEntry>;
}

export interface CachedSearchEntry {
  result: CatalogSearchResponse;
  youtubeHasMore: boolean;
}

const MAX_CACHE_ENTRIES = 16;

export function createEmptyFeedBucket(): FeedBucketState {
  return {
    items: [],
    page: 1,
    totalPages: 1,
    hasMore: false,
    loading: false,
    error: null,
    loaded: false,
    pages: {},
  };
}

export function setBoundedCache<K, V>(map: Map<K, V>, key: K, value: V): void {
  if (map.has(key)) map.delete(key);
  map.set(key, value);
  while (map.size > MAX_CACHE_ENTRIES) {
    const oldest = map.keys().next().value;
    if (oldest !== undefined) map.delete(oldest);
  }
}

export function applyFeedPageResponse(
  current: FeedBucketState,
  res: CatalogFeedResponse,
  safePage: number,
  refresh: boolean
): FeedBucketState {
  const resolvedPage = res.page || safePage;
  const hasItems = res.items.length > 0;
  const resolvedTotalPages = hasItems
    ? res.total_pages !== undefined
      ? Math.max(resolvedPage, res.total_pages)
      : Math.max(resolvedPage, res.has_more ? resolvedPage + 1 : resolvedPage, current.totalPages)
    : Math.max(1, current.totalPages);
  const basePages = refresh ? {} : current.pages;
  const nextPages = hasItems
    ? { ...basePages, [resolvedPage]: { items: res.items, hasMore: res.has_more } }
    : basePages;
  return {
    items: res.items,
    page: resolvedPage,
    totalPages: resolvedTotalPages,
    hasMore: res.has_more,
    loading: false,
    error: res.error,
    loaded: true,
    pages: nextPages,
  };
}
