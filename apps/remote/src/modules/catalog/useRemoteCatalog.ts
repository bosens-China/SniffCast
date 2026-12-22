import { useCallback, useEffect, useRef, useState } from "react";
import type {
  CatalogCard,
  CatalogDetailResponse,
  CatalogFeedKind,
  CatalogSearchResponse,
} from "@sniffcast/shared";
import { remoteApi } from "@/modules/hooks/client";
import {
  getDetailRouteKey,
  routeToDetailCard,
  type DetailRoute,
  type RemoteRoute,
} from "@/modules/routing/routes";

import {
  applyFeedPageResponse,
  createEmptyFeedBucket,
  setBoundedCache,
  type CachedSearchEntry,
  type FeedBucketState,
} from "./helpers";
import { useDetailPrefetch } from "./prefetch/useDetailPrefetch";

const createFeedBuckets = (): Record<CatalogFeedKind, FeedBucketState> => ({
  douban_top250: createEmptyFeedBucket(), imdb_top250: createEmptyFeedBucket(), monthly_hot: createEmptyFeedBucket(),
  hot: createEmptyFeedBucket(), latest_movies: createEmptyFeedBucket(), latest_tv: createEmptyFeedBucket(),
});
const createFeedSeqs = (): Record<CatalogFeedKind, number> => ({
  douban_top250: 0, imdb_top250: 0, monthly_hot: 0, hot: 0, latest_movies: 0, latest_tv: 0,
});

export function useRemoteCatalog(
  route: RemoteRoute,
  showToast: (message: string, isError?: boolean) => void,
  gatewayOnline = true,
  onSearchRecorded?: () => void
) {
  const [activeFeed, setActiveFeed] = useState<CatalogFeedKind>(
    route.name === "home" ? route.feed : "douban_top250"
  );
  const [feeds, setFeeds] = useState<Record<CatalogFeedKind, FeedBucketState>>(createFeedBuckets);
  const [torrserverAvailable, setTorrserverAvailable] = useState<boolean | null>(null);

  const [searchQuery, setSearchQuery] = useState(route.name === "search" ? route.query : "");
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchResult, setSearchResult] = useState<CatalogSearchResponse | null>(null);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [youtubeHasMore, setYoutubeHasMore] = useState(false);
  const [youtubeLoadingMore, setYoutubeLoadingMore] = useState(false);

  const [detailSeed, setDetailSeed] = useState<CatalogCard | null>(
    route.name === "detail" ? routeToDetailCard(route) : null
  );
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailResult, setDetailResult] = useState<CatalogDetailResponse | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);

  const feedsRef = useRef(feeds);
  const searchCacheRef = useRef<Map<string, CachedSearchEntry>>(new Map());
  const detailCacheRef = useRef<Map<string, CatalogDetailResponse>>(new Map());
  const activeDetailKeyRef = useRef<string>("");
  const feedSeqRef = useRef<Record<CatalogFeedKind, number>>(createFeedSeqs());
  const searchSeqRef = useRef(0);
  const ytMoreSeqRef = useRef(0);
  const detailSeqRef = useRef(0);
  const watchedSeqRef = useRef(0);

  const {
    resolveDetailShared,
    prefetchDetail,
    prefetchSearchResults,
    prefetchFeedItems,
    clearPrefetch,
  } = useDetailPrefetch({
    detailCacheRef,
    onTorrServerAvailable: setTorrserverAvailable,
  });

  useEffect(() => {
    feedsRef.current = feeds;
  }, [feeds]);

  const loadFeed = useCallback(async (feed: CatalogFeedKind, page = 1, refresh = false) => {
    const safePage = Math.max(1, Math.min(30, page));
    if (!refresh) {
      const cached = feedsRef.current[feed].pages[safePage];
      if (cached && cached.items.length > 0) {
        setFeeds((prev) => ({
          ...prev,
          [feed]: {
            ...prev[feed],
            items: cached.items,
            page: safePage,
            hasMore: cached.hasMore,
            loading: false,
            error: null,
            loaded: true,
          },
        }));
        prefetchFeedItems(cached.items);
        return;
      }
    }

    const seq = ++feedSeqRef.current[feed];
    setFeeds((prev) => ({
      ...prev,
      [feed]: { ...prev[feed], page: safePage, loading: true, error: null },
    }));

    try {
      const res = await remoteApi.getCatalogFeed(feed, safePage, refresh);
      if (feedSeqRef.current[feed] !== seq) return;
      setTorrserverAvailable(res.torrserver_available);
      setFeeds((prev) => ({
        ...prev,
        [feed]: applyFeedPageResponse(prev[feed], res, safePage, refresh),
      }));
      prefetchFeedItems(res.items);
    } catch (err) {
      if (feedSeqRef.current[feed] !== seq) return;
      const msg = err instanceof Error ? err.message : String(err);
      setFeeds((prev) => ({
        ...prev,
        [feed]: { ...prev[feed], loading: false, error: msg, loaded: true },
      }));
    }
  }, [prefetchFeedItems]);

  const runSearch = useCallback(async (rawQuery: string, forceRefresh = false) => {
    const q = rawQuery.trim();
    if (!q) return;
    const cacheKey = q.toLowerCase();
    const seq = ++searchSeqRef.current;
    ytMoreSeqRef.current += 1;
    setYoutubeLoadingMore(false);
    setSearchQuery(q);

    if (!forceRefresh) {
      const cached = searchCacheRef.current.get(cacheKey);
      if (cached) {
        setSearchLoading(false);
        setSearchError(null);
        setSearchResult(cached.result);
        setYoutubeHasMore(cached.youtubeHasMore);
        prefetchSearchResults(cached.result);
        return;
      }
    }

    setSearchLoading(true);
    setSearchError(null);
    setSearchResult(null);
    setYoutubeHasMore(false);

    try {
      const res = await remoteApi.searchCatalog(q);
      if (searchSeqRef.current !== seq) return;
      const hasMore = Boolean(res.youtube_has_more);
      setTorrserverAvailable(res.torrserver_available);
      setSearchResult(res);
      setYoutubeHasMore(hasMore);
      onSearchRecorded?.();
      if (Object.keys(res.errors ?? {}).length === 0) {
        setBoundedCache(searchCacheRef.current, cacheKey, { result: res, youtubeHasMore: hasMore });
      }
      prefetchSearchResults(res);
    } catch (err) {
      if (searchSeqRef.current !== seq) return;
      setSearchError(err instanceof Error ? err.message : String(err));
    } finally {
      if (searchSeqRef.current === seq) setSearchLoading(false);
    }
  }, [onSearchRecorded, prefetchSearchResults]);

  const loadMoreYouTube = useCallback(async () => {
    const q = searchQuery.trim();
    if (!q || !searchResult || youtubeLoadingMore || !youtubeHasMore) return;
    const offset = searchResult.youtube_items.length;
    const seq = ++ytMoreSeqRef.current;
    const querySeq = searchSeqRef.current;
    setYoutubeLoadingMore(true);

    try {
      const page = await remoteApi.searchCatalogYouTube(q, offset, 18);
      if (ytMoreSeqRef.current !== seq || searchSeqRef.current !== querySeq) return;
      if (page.error) {
        showToast(page.error, true);
        return;
      }
      setSearchResult((prev) => {
        if (!prev || prev.query.trim().toLowerCase() !== q.toLowerCase()) return prev;
        const existingIds = new Set(prev.youtube_items.map((item) => item.id || item.url));
        const appended = page.items.filter((item) => !existingIds.has(item.id || item.url));
        const merged: CatalogSearchResponse = {
          ...prev,
          youtube_items: [...prev.youtube_items, ...appended],
          youtube_has_more: page.has_more,
        };
        setBoundedCache(searchCacheRef.current, q.toLowerCase(), {
          result: merged,
          youtubeHasMore: page.has_more,
        });
        return merged;
      });
      setYoutubeHasMore(page.has_more);
    } catch (err) {
      if (ytMoreSeqRef.current !== seq) return;
      showToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      if (ytMoreSeqRef.current === seq) setYoutubeLoadingMore(false);
    }
  }, [searchQuery, searchResult, showToast, youtubeHasMore, youtubeLoadingMore]);

  const runDetail = useCallback(
    async (detailRoute: DetailRoute, options?: { byTitleOnly?: boolean; forceRefresh?: boolean }) => {
      const seed = routeToDetailCard(detailRoute);
      const cacheKey = getDetailRouteKey(detailRoute);
      const seq = ++detailSeqRef.current;
      activeDetailKeyRef.current = cacheKey;
      setDetailSeed(seed);
      setDetailError(null);

      if (!options?.forceRefresh) {
        const cached = detailCacheRef.current.get(cacheKey);
        if (cached) {
          setDetailLoading(false);
          setDetailResult(cached);
          return;
        }
      }

      setDetailLoading(true);
      setDetailResult(null);

      try {
        const res = await resolveDetailShared(detailRoute, options);
        if (detailSeqRef.current !== seq) return;
        setDetailResult(res);
      } catch (err) {
        if (detailSeqRef.current !== seq) return;
        setDetailError(err instanceof Error ? err.message : String(err));
      } finally {
        if (detailSeqRef.current === seq) setDetailLoading(false);
      }
    },
    [resolveDetailShared]
  );

  // Sync catalog data whenever URL route changes
  const homeFeed = route.name === "home" ? route.feed : null;
  const homePage = route.name === "home" ? route.page : 1;
  const routeSearchQuery = route.name === "search" ? route.query : "";
  const routeDetailKey = route.name === "detail" ? getDetailRouteKey(route) : "";
  const detailRouteRef = useRef<DetailRoute | null>(route.name === "detail" ? route : null);
  useEffect(() => {
    detailRouteRef.current = route.name === "detail" ? route : null;
  }, [route]);

  useEffect(() => {
    if (!homeFeed) return;
    setActiveFeed(homeFeed);
    void loadFeed(homeFeed, homePage, false);
  }, [homeFeed, homePage, loadFeed]);

  useEffect(() => {
    if (!routeSearchQuery) return;
    void runSearch(routeSearchQuery, false);
  }, [routeSearchQuery, runSearch]);

  useEffect(() => {
    if (!routeDetailKey || !detailRouteRef.current) return;
    void runDetail(detailRouteRef.current, { forceRefresh: false });
  }, [routeDetailKey, runDetail]);

  const prevGatewayOnlineRef = useRef(gatewayOnline);
  useEffect(() => {
    const cameOnline = gatewayOnline && !prevGatewayOnlineRef.current;
    prevGatewayOnlineRef.current = gatewayOnline;
    if (!cameOnline) return;
    const bucket = feedsRef.current[activeFeed];
    if (bucket.items.length === 0 && !bucket.loading && bucket.error) {
      void loadFeed(activeFeed, bucket.page || 1, false);
    }
  }, [activeFeed, gatewayOnline, loadFeed]);

  const refreshActiveFeed = useCallback(() => {
    const page = route.name === "home" ? route.page : feedsRef.current[activeFeed].page || 1;
    void loadFeed(activeFeed, page, true);
  }, [activeFeed, loadFeed, route]);

  const markEpisodeWatched = useCallback(
    async (seriesKey: string, episodeUrl: string, episodeLabel = "") => {
      const cleanKey = seriesKey.trim();
      const cleanUrl = episodeUrl.trim();
      if (!cleanKey || !cleanUrl) return;
      const seq = ++watchedSeqRef.current;

      const patchDetail = (prev: CatalogDetailResponse | null): CatalogDetailResponse | null => {
        if (!prev || prev.series_key !== cleanKey) return prev;
        const existing = prev.watched_episode_urls ?? [];
        const updated: CatalogDetailResponse = {
          ...prev,
          watched_episode_urls: existing.includes(cleanUrl) ? existing : [...existing, cleanUrl],
          last_watched_episode_url: cleanUrl,
          last_watched_episode_label:
            episodeLabel ||
            (cleanUrl === prev.last_watched_episode_url ? prev.last_watched_episode_label : ""),
        };
        if (activeDetailKeyRef.current) {
          setBoundedCache(detailCacheRef.current, activeDetailKeyRef.current, updated);
        }
        return updated;
      };
      setDetailResult(patchDetail);

      try {
        const synced = await remoteApi.markCatalogEpisodeWatched({
          series_key: cleanKey,
          episode_url: cleanUrl,
          episode_label: episodeLabel,
          watched: true,
        });
        if (watchedSeqRef.current !== seq) return;
        setDetailResult((prev) => {
          if (!prev || prev.series_key !== synced.series_key) return prev;
          const updated: CatalogDetailResponse = {
            ...prev,
            watched_episode_urls: synced.watched_urls,
            last_watched_episode_url: synced.last_episode_url,
            last_watched_episode_label: synced.last_episode_label,
          };
          if (activeDetailKeyRef.current) {
            setBoundedCache(detailCacheRef.current, activeDetailKeyRef.current, updated);
          }
          return updated;
        });
      } catch {
        // Non-fatal: playback still proceeds offline or on older gateways
      }
    },
    []
  );

  const refreshAfterConfigSave = useCallback(() => {
    for (const key of Object.keys(feedSeqRef.current) as CatalogFeedKind[]) {
      feedSeqRef.current[key] += 1;
    }
    searchSeqRef.current += 1;
    ytMoreSeqRef.current += 1;
    detailSeqRef.current += 1;
    watchedSeqRef.current += 1;
    searchCacheRef.current.clear();
    detailCacheRef.current.clear();
    clearPrefetch();
    setFeeds(createFeedBuckets());
    setSearchResult(null);
    setSearchError(null);
    setYoutubeHasMore(false);
    if (route.name === "search" && route.query.trim()) {
      void runSearch(route.query, true);
      return;
    }
    if (route.name === "detail") {
      void runDetail(route, { byTitleOnly: true, forceRefresh: true });
      return;
    }
    void loadFeed(activeFeed, 1, true);
  }, [activeFeed, clearPrefetch, loadFeed, route, runDetail, runSearch]);

  return {
    activeFeed,
    activeBucket: feeds[activeFeed],
    torrserverAvailable,
    searchQuery,
    searchLoading,
    searchResult,
    searchError,
    youtubeHasMore,
    youtubeLoadingMore,
    detailSeed,
    detailLoading,
    detailResult,
    detailError,
    refreshActiveFeed,
    loadMoreYouTube,
    prefetchDetail,
    markEpisodeWatched,
    refreshAfterConfigSave,
  };
}
