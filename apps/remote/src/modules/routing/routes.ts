import type {
  CatalogCard,
  CatalogFeedKind,
  CatalogMediaKind,
  CatalogResolveMode,
  CatalogSourceKind,
  CatalogYouTubeItem,
  PlaybackCatalogContext,
} from "@sniffcast/shared";
import type { RemoteSection } from "@/modules/layout/types";

export type SearchSourceTab = "all" | "online" | "youtube" | "magnet";

export interface HomeRoute {
  name: "home";
  feed: CatalogFeedKind;
  page: number;
}

export interface SearchRoute {
  name: "search";
  query: string;
  tab: SearchSourceTab;
}

export interface DetailRoute {
  name: "detail";
  source: CatalogSourceKind | "";
  detailUrl: string;
  title: string;
  year: string;
  rating: string;
  posterUrl: string;
  mediaKind: CatalogMediaKind;
  badge: string;
  mode?: CatalogResolveMode;
}

export interface YouTubeDetailRoute {
  name: "youtube";
  url: string;
  title: string;
  posterUrl: string;
  channel: string;
  durationSec: number;
}

export interface SniffRoute {
  name: "sniff";
}

export interface HistoryRoute {
  name: "history";
}

export type RemoteRoute =
  | HomeRoute
  | SearchRoute
  | DetailRoute
  | YouTubeDetailRoute
  | SniffRoute
  | HistoryRoute;

const VALID_FEEDS = new Set<CatalogFeedKind>([
  "douban_top250",
  "imdb_top250",
  "monthly_hot",
  "hot",
  "latest_movies",
  "latest_tv",
]);
const VALID_TABS = new Set<SearchSourceTab>(["all", "online", "youtube", "magnet"]);
const VALID_SOURCES = new Set<CatalogSourceKind>(["4kvm", "cilixiong"]);
const VALID_MEDIA_KINDS = new Set<CatalogMediaKind>(["movie", "drama", "unknown"]);
const FEED_BACK_LABELS: Record<CatalogFeedKind, string> = {
  douban_top250: "返回豆瓣 Top250",
  imdb_top250: "返回 IMDB Top250",
  monthly_hot: "返回月度排行",
  hot: "返回热播榜",
  latest_movies: "返回最新电影",
  latest_tv: "返回最近剧集",
};

export function createHomeRoute(
  feed: CatalogFeedKind = "douban_top250",
  page = 1
): HomeRoute {
  const safeFeed = VALID_FEEDS.has(feed) ? feed : "douban_top250";
  const safePage = Number.isFinite(page) ? Math.max(1, Math.min(30, Math.floor(page))) : 1;
  return { name: "home", feed: safeFeed, page: safePage };
}

export function createSearchRoute(
  query: string,
  tab: SearchSourceTab = "all"
): SearchRoute {
  return {
    name: "search",
    query: query.trim(),
    tab: VALID_TABS.has(tab) ? tab : "all",
  };
}

export function detailCardToRoute(
  card: CatalogCard,
  mode: CatalogResolveMode = "aggregate"
): DetailRoute {
  return {
    name: "detail",
    source: VALID_SOURCES.has(card.source) ? card.source : "",
    detailUrl: (card.detail_url || "").trim(),
    title: (card.title || "").trim(),
    year: (card.year || "").trim(),
    rating: (card.rating || "").trim(),
    posterUrl: (card.poster_url || "").trim(),
    mediaKind: VALID_MEDIA_KINDS.has(card.media_kind) ? card.media_kind : "unknown",
    badge: (card.badge || "").trim(),
    mode,
  };
}

export function youtubeItemToDetailRoute(item: CatalogYouTubeItem): YouTubeDetailRoute {
  return {
    name: "youtube",
    url: (item.url || "").trim(),
    title: (item.title || "").trim(),
    posterUrl: (item.thumbnail_url || "").trim(),
    channel: (item.channel || "").trim(),
    durationSec: Number.isFinite(item.duration_sec) ? Math.max(0, Math.floor(item.duration_sec)) : 0,
  };
}

export function catalogContextToDetailRoute(ctx: PlaybackCatalogContext): DetailRoute {
  return {
    name: "detail",
    source: ctx.source === "4kvm" || ctx.source === "cilixiong" ? ctx.source : "",
    detailUrl: (ctx.detail_url || "").trim(),
    title: (ctx.title || "").trim(),
    year: (ctx.year || "").trim(),
    rating: (ctx.rating || "").trim(),
    posterUrl: (ctx.poster_url || "").trim(),
    mediaKind: VALID_MEDIA_KINDS.has(ctx.media_kind) ? ctx.media_kind : "unknown",
    badge: (ctx.badge || "").trim(),
  };
}

export function routeToDetailCard(route: DetailRoute): CatalogCard {
  const source: CatalogSourceKind =
    route.source === "4kvm" || route.source === "cilixiong" ? route.source : "4kvm";
  return {
    id: `${source}:${route.detailUrl || route.title}`,
    source,
    title: route.title || "影片详情",
    year: route.year,
    rating: route.rating,
    badge: route.badge,
    poster_url: route.posterUrl,
    detail_url: route.detailUrl,
    media_kind: route.mediaKind,
  };
}

export function getDetailRouteKey(route: DetailRoute): string {
  const mode = route.mode === "source_only" ? "source_only" : "aggregate";
  return `${mode}|${route.source}|${route.detailUrl}|${route.title.toLowerCase()}|${route.year}`;
}

export function parseRemoteRoute(pathname: string, search: string): RemoteRoute {
  const cleanPath = (pathname || "/").replace(/\/+$/, "") || "/";
  const rawSearch = search.startsWith("?") ? search.slice(1) : search;
  const params = new URLSearchParams(rawSearch);

  if (cleanPath === "/sniff") {
    return { name: "sniff" };
  }
  if (cleanPath === "/history") {
    return { name: "history" };
  }
  if (cleanPath === "/search") {
    const query = (params.get("q") || "").trim();
    const rawTab = (params.get("tab") || "all").trim().toLowerCase() as SearchSourceTab;
    if (!query) {
      return createHomeRoute();
    }
    return createSearchRoute(query, VALID_TABS.has(rawTab) ? rawTab : "all");
  }
  if (cleanPath === "/detail") {
    const rawSource = (params.get("source") || "").trim().toLowerCase();
    const detailUrl = (params.get("url") || "").trim();
    const title = (params.get("title") || "").trim();
    if (rawSource === "youtube" && detailUrl) {
      const rawDuration = Number(params.get("duration") || "0");
      return {
        name: "youtube",
        url: detailUrl,
        title,
        posterUrl: (params.get("poster") || "").trim(),
        channel: (params.get("channel") || "").trim(),
        durationSec: Number.isFinite(rawDuration) ? Math.max(0, Math.floor(rawDuration)) : 0,
      };
    }
    const source: CatalogSourceKind | "" =
      rawSource === "4kvm" || rawSource === "cilixiong" ? rawSource : "";
    if (!title && !detailUrl) {
      return createHomeRoute();
    }
    const rawKind = (params.get("kind") || "unknown").trim().toLowerCase() as CatalogMediaKind;
    const rawMode = (params.get("mode") || "").trim().toLowerCase();
    return {
      name: "detail",
      source,
      detailUrl,
      title,
      year: (params.get("year") || "").trim(),
      rating: (params.get("rating") || "").trim(),
      posterUrl: (params.get("poster") || "").trim(),
      mediaKind: VALID_MEDIA_KINDS.has(rawKind) ? rawKind : "unknown",
      badge: (params.get("badge") || "").trim(),
      mode: rawMode === "source_only" ? "source_only" : "aggregate",
    };
  }

  const rawFeed = (params.get("feed") || "douban_top250").trim() as CatalogFeedKind;
  const rawPage = Number(params.get("page") || "1");
  return createHomeRoute(rawFeed, Number.isFinite(rawPage) ? rawPage : 1);
}

export function buildRemoteUrl(route: RemoteRoute): string {
  switch (route.name) {
    case "sniff":
      return "/sniff";
    case "history":
      return "/history";
    case "search": {
      const qs = new URLSearchParams();
      if (route.query.trim()) qs.set("q", route.query.trim());
      if (route.tab !== "all") qs.set("tab", route.tab);
      const encoded = qs.toString();
      return encoded ? `/search?${encoded}` : "/";
    }
    case "detail": {
      const qs = new URLSearchParams();
      if (route.title) qs.set("title", route.title);
      if (route.source) qs.set("source", route.source);
      if (route.detailUrl) qs.set("url", route.detailUrl);
      if (route.year) qs.set("year", route.year);
      if (route.rating) qs.set("rating", route.rating);
      if (route.mediaKind && route.mediaKind !== "unknown") qs.set("kind", route.mediaKind);
      if (route.badge) qs.set("badge", route.badge);
      if (route.mode === "source_only") qs.set("mode", "source_only");
      if (route.posterUrl && route.posterUrl.length <= 320) qs.set("poster", route.posterUrl);
      const encoded = qs.toString();
      return encoded ? `/detail?${encoded}` : "/";
    }
    case "youtube": {
      const qs = new URLSearchParams();
      qs.set("source", "youtube");
      if (route.url) qs.set("url", route.url);
      if (route.title) qs.set("title", route.title);
      if (route.channel) qs.set("channel", route.channel);
      if (route.durationSec > 0) qs.set("duration", String(Math.floor(route.durationSec)));
      if (route.posterUrl && route.posterUrl.length <= 320) qs.set("poster", route.posterUrl);
      return `/detail?${qs.toString()}`;
    }
    case "home": {
      const qs = new URLSearchParams();
      if (route.feed !== "douban_top250") qs.set("feed", route.feed);
      if (route.page > 1) qs.set("page", String(route.page));
      const encoded = qs.toString();
      return encoded ? `/?${encoded}` : "/";
    }
  }
}

export function getRouteSection(route: RemoteRoute): RemoteSection {
  if (route.name === "sniff") return "sniff";
  if (route.name === "history") return "history";
  return "discover";
}

export function getBackLabelForRoute(prev: RemoteRoute | null): string {
  if (!prev) return "返回首页";
  switch (prev.name) {
    case "search":
      return "返回搜索结果";
    case "detail":
    case "youtube":
      return prev.title ? `返回「${prev.title}」` : "返回详情";
    case "history":
      return "返回观看历史";
    case "sniff":
      return "返回解析页";
    case "home":
      return FEED_BACK_LABELS[prev.feed] ?? "返回首页";
  }
}
