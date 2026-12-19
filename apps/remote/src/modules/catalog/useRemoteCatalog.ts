import { useCallback, useEffect, useRef, useState } from "react";
import type {
  CatalogCard,
  CatalogDetailResponse,
  CatalogFeedKind,
  CatalogSearchResponse,
} from "@sniffcast/shared";
import { remoteApi } from "@/modules/hooks/client";

export type CatalogViewMode = "feed" | "search" | "detail";

interface FeedPageEntry {
  items: CatalogCard[];
  hasMore: boolean;
}

interface FeedBucketState {
  items: CatalogCard[];
  page: number;
  totalPages: number;
  hasMore: boolean;
  loading: boolean;
  error: string | null;
  loaded: boolean;
  pages: Record<number, FeedPageEntry>;
}

function createEmptyBucket(): FeedBucketState {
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

export function useRemoteCatalog(
  showToast: (message: string, isError?: boolean) => void,
  gatewayOnline = true
) {
  const [activeFeed, setActiveFeed] = useState<CatalogFeedKind>("douban_top250");
  const [feeds, setFeeds] = useState<Record<CatalogFeedKind, FeedBucketState>>({
    douban_top250: createEmptyBucket(),
    hot: createEmptyBucket(),
  });
  const [torrserverAvailable, setTorrserverAvailable] = useState<boolean | null>(
    null
  );

  const [view, setView] = useState<CatalogViewMode>("feed");
  const [previousView, setPreviousView] = useState<"feed" | "search">("feed");

  const [searchQuery, setSearchQuery] = useState("");
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchResult, setSearchResult] = useState<CatalogSearchResponse | null>(
    null
  );
  const [searchError, setSearchError] = useState<string | null>(null);

  const [detailSeed, setDetailSeed] = useState<CatalogCard | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailResult, setDetailResult] = useState<CatalogDetailResponse | null>(
    null
  );
  const [detailError, setDetailError] = useState<string | null>(null);

  const feedSeqRef = useRef<Record<CatalogFeedKind, number>>({
    douban_top250: 0,
    hot: 0,
  });
  const searchSeqRef = useRef(0);
  const detailSeqRef = useRef(0);
  const watchedSeqRef = useRef(0);

  const loadFeed = useCallback(
    async (feed: CatalogFeedKind, page = 1, refresh = false) => {
      const safePage = Math.max(1, Math.min(30, page));
      const seq = ++feedSeqRef.current[feed];

      setFeeds((prev) => ({
        ...prev,
        [feed]: {
          ...prev[feed],
          loading: true,
          error: null,
        },
      }));

      try {
        const res = await remoteApi.getCatalogFeed(feed, safePage, refresh);
        if (feedSeqRef.current[feed] !== seq) return;
        setTorrserverAvailable(res.torrserver_available);
        setFeeds((prev) => {
          const current = prev[feed];
          const resolvedPage = res.page || safePage;
          const hasItems = res.items.length > 0;
          const resolvedTotalPages = hasItems
            ? res.total_pages !== undefined
              ? Math.max(resolvedPage, res.total_pages)
              : Math.max(
                  resolvedPage,
                  res.has_more ? resolvedPage + 1 : resolvedPage,
                  current.totalPages
                )
            : Math.max(1, current.totalPages);
          const basePages = refresh ? {} : current.pages;
          const nextPages = hasItems
            ? {
                ...basePages,
                [resolvedPage]: {
                  items: res.items,
                  hasMore: res.has_more,
                },
              }
            : basePages;
          return {
            ...prev,
            [feed]: {
              items: res.items,
              page: resolvedPage,
              totalPages: resolvedTotalPages,
              hasMore: res.has_more,
              loading: false,
              error: res.error,
              loaded: true,
              pages: nextPages,
            },
          };
        });
      } catch (err) {
        if (feedSeqRef.current[feed] !== seq) return;
        const msg = err instanceof Error ? err.message : String(err);
        setFeeds((prev) => ({
          ...prev,
          [feed]: {
            ...prev[feed],
            loading: false,
            error: msg,
            loaded: true,
          },
        }));
      }
    },
    []
  );

  useEffect(() => {
    void loadFeed("douban_top250", 1, false);
  }, [loadFeed]);

  const prevGatewayOnlineRef = useRef(gatewayOnline);
  useEffect(() => {
    const cameOnline = gatewayOnline && !prevGatewayOnlineRef.current;
    prevGatewayOnlineRef.current = gatewayOnline;
    if (!cameOnline) return;
    const bucket = feeds[activeFeed];
    if (bucket.items.length === 0 && !bucket.loading && bucket.error) {
      void loadFeed(activeFeed, 1, false);
    }
  }, [activeFeed, feeds, gatewayOnline, loadFeed]);

  const selectFeed = useCallback(
    (feed: CatalogFeedKind) => {
      setActiveFeed(feed);
      setView("feed");
      if (!feeds[feed].loaded && !feeds[feed].loading) {
        void loadFeed(feed, 1, false);
      }
    },
    [feeds, loadFeed]
  );

  const refreshActiveFeed = useCallback(() => {
    const currentPage = feeds[activeFeed].page || 1;
    void loadFeed(activeFeed, currentPage, true);
  }, [activeFeed, feeds, loadFeed]);

  const goToFeedPage = useCallback(
    (targetPage: number) => {
      const safePage = Math.max(1, Math.min(30, targetPage));
      const bucket = feeds[activeFeed];
      if (bucket.loading || safePage === bucket.page) return;
      const cached = bucket.pages[safePage];
      if (cached && cached.items.length > 0) {
        setFeeds((prev) => ({
          ...prev,
          [activeFeed]: {
            ...prev[activeFeed],
            items: cached.items,
            page: safePage,
            hasMore: cached.hasMore,
            error: null,
          },
        }));
        return;
      }
      void loadFeed(activeFeed, safePage, false);
    },
    [activeFeed, feeds, loadFeed]
  );

  const searchCatalog = useCallback(
    async (rawQuery: string) => {
      const q = rawQuery.trim();
      if (!q) {
        showToast("请输入影片名称或粘贴视频链接", true);
        return;
      }
      const seq = ++searchSeqRef.current;
      setSearchQuery(q);
      setView("search");
      setSearchLoading(true);
      setSearchError(null);
      setSearchResult(null);

      try {
        const res = await remoteApi.searchCatalog(q);
        if (searchSeqRef.current !== seq) return;
        setTorrserverAvailable(res.torrserver_available);
        setSearchResult(res);
      } catch (err) {
        if (searchSeqRef.current !== seq) return;
        const msg = err instanceof Error ? err.message : String(err);
        setSearchError(msg);
      } finally {
        if (searchSeqRef.current === seq) {
          setSearchLoading(false);
        }
      }
    },
    [showToast]
  );

  const openItem = useCallback(
    async (
      card: CatalogCard,
      options?: { byTitleOnly?: boolean; preservePreviousView?: boolean }
    ) => {
      const seq = ++detailSeqRef.current;
      if (!options?.preservePreviousView) {
        setPreviousView(view === "search" ? "search" : "feed");
      }
      setView("detail");
      setDetailSeed(card);
      setDetailLoading(true);
      setDetailError(null);
      setDetailResult(null);

      try {
        const res = await remoteApi.resolveCatalogItem(
          options?.byTitleOnly
            ? {
                title: card.title,
                year: card.year,
                rating: card.rating,
                poster_url: card.poster_url,
              }
            : {
                title: card.title,
                source: card.source,
                detail_url: card.detail_url,
                year: card.year,
                rating: card.rating,
                poster_url: card.poster_url,
              }
        );
        if (detailSeqRef.current !== seq) return;
        setTorrserverAvailable(res.torrserver_available);
        setDetailResult(res);
      } catch (err) {
        if (detailSeqRef.current !== seq) return;
        setDetailError(err instanceof Error ? err.message : String(err));
      } finally {
        if (detailSeqRef.current === seq) {
          setDetailLoading(false);
        }
      }
    },
    [view]
  );

  const ensureActiveFeedLoaded = useCallback(() => {
    const bucket = feeds[activeFeed];
    if (!bucket.loaded && !bucket.loading) {
      void loadFeed(activeFeed, 1, false);
    }
  }, [activeFeed, feeds, loadFeed]);

  const backFromDetail = useCallback(() => {
    setView(previousView);
    if (previousView === "feed") {
      ensureActiveFeedLoaded();
    }
  }, [previousView, ensureActiveFeedLoaded]);

  const backToFeed = useCallback(() => {
    setView("feed");
    ensureActiveFeedLoaded();
  }, [ensureActiveFeedLoaded]);

  const markEpisodeWatched = useCallback(
    async (seriesKey: string, episodeUrl: string, episodeLabel = "") => {
      const cleanKey = seriesKey.trim();
      const cleanUrl = episodeUrl.trim();
      if (!cleanKey || !cleanUrl) return;
      const seq = ++watchedSeqRef.current;
      setDetailResult((prev) => {
        if (!prev || prev.series_key !== cleanKey) return prev;
        const existing = prev.watched_episode_urls ?? [];
        return {
          ...prev,
          watched_episode_urls: existing.includes(cleanUrl)
            ? existing
            : [...existing, cleanUrl],
          last_watched_episode_url: cleanUrl,
          last_watched_episode_label:
            episodeLabel ||
            (cleanUrl === prev.last_watched_episode_url
              ? prev.last_watched_episode_label
              : ""),
        };
      });
      try {
        const synced = await remoteApi.markCatalogEpisodeWatched({
          series_key: cleanKey,
          episode_url: cleanUrl,
          episode_label: episodeLabel,
          watched: true,
        });
        if (watchedSeqRef.current !== seq) return;
        setDetailResult((prev) =>
          !prev || prev.series_key !== synced.series_key
            ? prev
            : {
                ...prev,
                watched_episode_urls: synced.watched_urls,
                last_watched_episode_url: synced.last_episode_url,
                last_watched_episode_label: synced.last_episode_label,
              }
        );
      } catch {
        // Non-fatal: playback still proceeds offline or on older gateways
      }
    },
    []
  );

  const refreshAfterConfigSave = useCallback(() => {
    feedSeqRef.current.douban_top250 += 1;
    feedSeqRef.current.hot += 1;
    searchSeqRef.current += 1;
    detailSeqRef.current += 1;
    watchedSeqRef.current += 1;
    setFeeds({
      douban_top250: createEmptyBucket(),
      hot: createEmptyBucket(),
    });
    setSearchResult(null);
    setSearchError(null);
    if (view === "search" && searchQuery.trim()) {
      void searchCatalog(searchQuery);
      return;
    }
    if (view === "detail" && detailSeed) {
      setPreviousView("feed");
      void openItem(detailSeed, {
        byTitleOnly: true,
        preservePreviousView: true,
      });
      return;
    }
    void loadFeed(activeFeed, 1, true);
  }, [activeFeed, detailSeed, loadFeed, openItem, searchCatalog, searchQuery, view]);

  return {
    activeFeed, activeBucket: feeds[activeFeed], torrserverAvailable,
    view, previousView, searchQuery, searchLoading, searchResult, searchError,
    detailSeed, detailLoading, detailResult, detailError,
    selectFeed, refreshActiveFeed, goToFeedPage, searchCatalog, openItem,
    markEpisodeWatched, backFromDetail, backToFeed, refreshAfterConfigSave,
  };
}
