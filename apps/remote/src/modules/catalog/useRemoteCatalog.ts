import { useCallback, useEffect, useRef, useState } from "react";
import type {
  CatalogCard,
  CatalogDetailResponse,
  CatalogFeedKind,
  CatalogSearchResponse,
} from "@sniffcast/shared";
import { remoteApi } from "@/modules/hooks/client";
import { appendUniqueCards } from "./helpers";

export type CatalogViewMode = "feed" | "search" | "detail";

interface FeedBucketState {
  items: CatalogCard[];
  page: number;
  hasMore: boolean;
  loading: boolean;
  loadingMore: boolean;
  error: string | null;
  loaded: boolean;
}

function createEmptyBucket(): FeedBucketState {
  return {
    items: [],
    page: 1,
    hasMore: false,
    loading: false,
    loadingMore: false,
    error: null,
    loaded: false,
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

  const loadFeed = useCallback(
    async (feed: CatalogFeedKind, page = 1, refresh = false) => {
      const isLoadMore = page > 1 && !refresh;
      const seq = ++feedSeqRef.current[feed];

      setFeeds((prev) => ({
        ...prev,
        [feed]: {
          ...prev[feed],
          loading: !isLoadMore,
          loadingMore: isLoadMore,
          error: isLoadMore ? prev[feed].error : null,
        },
      }));

      try {
        const res = await remoteApi.getCatalogFeed(feed, page, refresh);
        if (feedSeqRef.current[feed] !== seq) return;
        setTorrserverAvailable(res.torrserver_available);
        setFeeds((prev) => {
          const current = prev[feed];
          const loadMoreFailed = isLoadMore && Boolean(res.error) && res.items.length === 0;
          const nextItems = isLoadMore
            ? appendUniqueCards(current.items, res.items)
            : res.items;
          return {
            ...prev,
            [feed]: {
              items: nextItems,
              page: loadMoreFailed ? current.page : res.page,
              hasMore: loadMoreFailed ? current.hasMore : res.has_more,
              loading: false,
              loadingMore: false,
              error: res.error,
              loaded: true,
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
            loadingMore: false,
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
    void loadFeed(activeFeed, 1, true);
  }, [activeFeed, loadFeed]);

  const loadMoreFeed = useCallback(() => {
    const bucket = feeds[activeFeed];
    if (!bucket.hasMore || bucket.loading || bucket.loadingMore) return;
    void loadFeed(activeFeed, bucket.page + 1, false);
  }, [activeFeed, feeds, loadFeed]);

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

  const refreshAfterConfigSave = useCallback(() => {
    feedSeqRef.current.douban_top250 += 1;
    feedSeqRef.current.hot += 1;
    searchSeqRef.current += 1;
    detailSeqRef.current += 1;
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
    activeFeed,
    activeBucket: feeds[activeFeed],
    torrserverAvailable,
    view,
    previousView,
    searchQuery,
    searchLoading,
    searchResult,
    searchError,
    detailSeed,
    detailLoading,
    detailResult,
    detailError,
    selectFeed,
    refreshActiveFeed,
    loadMoreFeed,
    searchCatalog,
    openItem,
    backFromDetail,
    backToFeed,
    refreshAfterConfigSave,
  };
}
