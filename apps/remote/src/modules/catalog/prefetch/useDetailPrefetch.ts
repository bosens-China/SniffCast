import { type RefObject, useCallback, useEffect, useRef } from "react";
import type {
  CatalogCard,
  CatalogDetailResponse,
  CatalogResolveMode,
  CatalogSearchResponse,
} from "@sniffcast/shared";
import { remoteApi } from "@/modules/hooks/client";
import {
  detailCardToRoute,
  getDetailRouteKey,
  routeToDetailCard,
  type DetailRoute,
} from "@/modules/routing/routes";
import { setBoundedCache } from "../helpers";

const MAX_PREFETCH_CONCURRENCY = 2;
const MAX_SEARCH_ONLINE_PREFETCH = 6;
const MAX_SEARCH_MAGNET_PREFETCH = 4;
const MAX_FEED_PREFETCH = 4;

interface UseDetailPrefetchOptions {
  detailCacheRef: RefObject<Map<string, CatalogDetailResponse>>;
  onTorrServerAvailable?: (available: boolean) => void;
}

export interface ResolveDetailOptions {
  byTitleOnly?: boolean;
  forceRefresh?: boolean;
}

/**
 * Bounded background detail prefetching with shared in-flight deduplication.
 * Ensures clicking a prefetched card resolves instantaneously from cache or
 * joins the exact same in-flight promise instead of sending a duplicate request.
 */
export function useDetailPrefetch({
  detailCacheRef,
  onTorrServerAvailable,
}: UseDetailPrefetchOptions) {
  const inflightRef = useRef<Map<string, Promise<CatalogDetailResponse>>>(
    new Map()
  );
  const queueRef = useRef<Array<{ card: CatalogCard; mode: CatalogResolveMode }>>([]);
  const queuedKeysRef = useRef<Set<string>>(new Set());
  const activeCountRef = useRef(0);
  const epochRef = useRef(0);
  const onTorrRef = useRef(onTorrServerAvailable);

  useEffect(() => {
    onTorrRef.current = onTorrServerAvailable;
  }, [onTorrServerAvailable]);

  const resolveDetailShared = useCallback(
    (
      detailRoute: DetailRoute,
      options?: ResolveDetailOptions
    ): Promise<CatalogDetailResponse> => {
      const seed = routeToDetailCard(detailRoute);
      const cacheKey = getDetailRouteKey(detailRoute);

      if (!options?.forceRefresh) {
        const existing = inflightRef.current.get(cacheKey);
        if (existing) return existing;
      }

      const epoch = epochRef.current;
      const promise = remoteApi
        .resolveCatalogItem(
          options?.byTitleOnly
            ? {
                title: seed.title,
                year: seed.year,
                rating: seed.rating,
                poster_url: seed.poster_url,
                ...(detailRoute.mode === "source_only" ? { mode: "source_only" as const } : {}),
              }
            : {
                title: seed.title,
                source: detailRoute.source,
                detail_url: detailRoute.detailUrl,
                year: seed.year,
                rating: seed.rating,
                poster_url: seed.poster_url,
                ...(detailRoute.mode === "source_only" ? { mode: "source_only" as const } : {}),
              }
        )
        .then((res) => {
          if (epochRef.current === epoch) {
            onTorrRef.current?.(res.torrserver_available);
            if (Object.keys(res.errors ?? {}).length === 0) {
              setBoundedCache(detailCacheRef.current, cacheKey, res);
            }
          }
          return res;
        })
        .finally(() => {
          if (inflightRef.current.get(cacheKey) === promise) {
            inflightRef.current.delete(cacheKey);
          }
        });

      if (!options?.forceRefresh) {
        inflightRef.current.set(cacheKey, promise);
      }
      return promise;
    },
    [detailCacheRef]
  );

  const drainQueue = useCallback(() => {
    while (
      activeCountRef.current < MAX_PREFETCH_CONCURRENCY &&
      queueRef.current.length > 0
    ) {
      const entry = queueRef.current.shift();
      if (!entry) break;
      const detailRoute = detailCardToRoute(entry.card, entry.mode);
      const cacheKey = getDetailRouteKey(detailRoute);
      queuedKeysRef.current.delete(cacheKey);

      if (
        (!detailRoute.title && !detailRoute.detailUrl) ||
        detailCacheRef.current.has(cacheKey) ||
        inflightRef.current.has(cacheKey)
      ) {
        continue;
      }

      activeCountRef.current += 1;
      resolveDetailShared(detailRoute)
        .catch(() => {
          // Silent background prefetch: never surface errors to the user
        })
        .finally(() => {
          activeCountRef.current = Math.max(0, activeCountRef.current - 1);
          drainQueueRef.current();
        });
    }
  }, [detailCacheRef, resolveDetailShared]);

  const drainQueueRef = useRef(drainQueue);
  useEffect(() => {
    drainQueueRef.current = drainQueue;
  }, [drainQueue]);

  const enqueueCards = useCallback(
    (cards: CatalogCard[], mode: CatalogResolveMode = "aggregate", priority = false) => {
      for (const card of cards) {
        const detailRoute = detailCardToRoute(card, mode);
        const cacheKey = getDetailRouteKey(detailRoute);
        if (
          (!detailRoute.title && !detailRoute.detailUrl) ||
          detailCacheRef.current.has(cacheKey) ||
          inflightRef.current.has(cacheKey) ||
          queuedKeysRef.current.has(cacheKey)
        ) {
          continue;
        }
        queuedKeysRef.current.add(cacheKey);
        if (priority) {
          queueRef.current.unshift({ card, mode });
        } else {
          queueRef.current.push({ card, mode });
        }
      }
      drainQueue();
    },
    [detailCacheRef, drainQueue]
  );

  const prefetchDetail = useCallback(
    (card: CatalogCard, mode: CatalogResolveMode = "aggregate") => {
      enqueueCards([card], mode, true);
    },
    [enqueueCards]
  );

  const prefetchSearchResults = useCallback(
    (res: CatalogSearchResponse) => {
      const onlineDramas = res.online_items.filter(
        (item) => item.media_kind === "drama"
      );
      const onlineOthers = res.online_items.filter(
        (item) => item.media_kind !== "drama"
      );
      const onlineBatch = [...onlineDramas, ...onlineOthers].slice(
        0,
        MAX_SEARCH_ONLINE_PREFETCH
      );
      const magnetBatch = res.magnet_items.slice(0, MAX_SEARCH_MAGNET_PREFETCH);
      enqueueCards([...onlineBatch, ...magnetBatch], "source_only", false);
    },
    [enqueueCards]
  );

  const prefetchFeedItems = useCallback(
    (items: CatalogCard[]) => {
      enqueueCards(items.slice(0, MAX_FEED_PREFETCH), "aggregate", false);
    },
    [enqueueCards]
  );

  const clearPrefetch = useCallback(() => {
    epochRef.current += 1;
    queueRef.current = [];
    queuedKeysRef.current.clear();
    inflightRef.current.clear();
  }, []);

  return {
    resolveDetailShared,
    prefetchDetail,
    prefetchSearchResults,
    prefetchFeedItems,
    clearPrefetch,
  };
}
