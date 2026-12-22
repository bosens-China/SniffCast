import { useCallback, useEffect, useMemo, useRef } from "react";
import { useLocation, useNavigate, useNavigationType } from "react-router";
import type {
  CatalogCard,
  CatalogFeedKind,
  CatalogResolveMode,
  PlaybackCatalogContext,
} from "@sniffcast/shared";
import type { RemoteSection } from "@/modules/layout/types";
import {
  buildRemoteUrl,
  catalogContextToDetailRoute,
  createHomeRoute,
  createSearchRoute,
  detailCardToRoute,
  getBackLabelForRoute,
  parseRemoteRoute,
  type RemoteRoute,
  type SearchSourceTab,
} from "./routes";

interface RouteLocationState {
  prevRoute?: RemoteRoute | null;
}

function readRouterHistoryIdx(): number {
  if (typeof window === "undefined") return 0;
  const raw = window.history.state;
  if (raw && typeof raw === "object" && typeof (raw as { idx?: unknown }).idx === "number") {
    return (raw as { idx: number }).idx;
  }
  return 0;
}

function scrollWindowTo(top: number): void {
  if (typeof window === "undefined") return;
  try {
    window.scrollTo({ top, left: 0, behavior: "instant" as ScrollBehavior });
  } catch {
    window.scrollTo(0, top);
  }
}

export function useRemoteRouter() {
  const location = useLocation();
  const navigationType = useNavigationType();
  const rrNavigate = useNavigate();

  const routeKey = `${location.pathname}${location.search}`;
  const route = useMemo(
    () => parseRemoteRoute(location.pathname, location.search),
    [location.pathname, location.search]
  );

  const locationState = (location.state ?? null) as RouteLocationState | null;
  const previousRoute = locationState?.prevRoute ?? null;
  const canGoBack = readRouterHistoryIdx() > 0;

  const routeRef = useRef(route);
  const prevRouteRef = useRef(previousRoute);
  const activeKeyRef = useRef(routeKey);
  const scrollPositionsRef = useRef<Map<string, number>>(new Map());
  const pendingActionRef = useRef<{ type: "push" | "pop" | "replace"; preserveScroll?: boolean } | null>(null);
  const pendingScrollYRef = useRef<number | null>(null);
  const restoringScrollRef = useRef(false);

  useEffect(() => {
    routeRef.current = route;
    prevRouteRef.current = previousRoute;
  }, [route, previousRoute]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const prevRestoration = window.history.scrollRestoration;
    window.history.scrollRestoration = "manual";
    const handleScroll = () => {
      if (restoringScrollRef.current) return;
      scrollPositionsRef.current.set(activeKeyRef.current, window.scrollY);
    };
    window.addEventListener("scroll", handleScroll, { passive: true });
    return () => {
      window.removeEventListener("scroll", handleScroll);
      window.history.scrollRestoration = prevRestoration;
    };
  }, []);

  useEffect(() => {
    if (activeKeyRef.current !== routeKey) {
      const pending = pendingActionRef.current;
      pendingActionRef.current = null;
      activeKeyRef.current = routeKey;

      if (navigationType === "POP" || pending?.type === "pop") {
        pendingScrollYRef.current = scrollPositionsRef.current.get(routeKey) ?? 0;
      } else if (pending?.preserveScroll) {
        pendingScrollYRef.current = null;
      } else {
        pendingScrollYRef.current = 0;
      }
    }

    const targetY = pendingScrollYRef.current;
    if (targetY === null) {
      restoringScrollRef.current = false;
      return;
    }

    restoringScrollRef.current = true;
    scrollWindowTo(targetY);
    let frame2 = 0;
    const frame1 = window.requestAnimationFrame(() => {
      scrollWindowTo(targetY);
      frame2 = window.requestAnimationFrame(() => {
        pendingScrollYRef.current = null;
        restoringScrollRef.current = false;
      });
    });
    return () => {
      window.cancelAnimationFrame(frame1);
      window.cancelAnimationFrame(frame2);
    };
  }, [routeKey, navigationType]);

  const navigate = useCallback(
    (next: RemoteRoute, options?: { replace?: boolean; preserveScroll?: boolean }) => {
      const current = routeRef.current;
      const nextUrl = buildRemoteUrl(next);
      const currentUrl = buildRemoteUrl(current);
      if (nextUrl === currentUrl) {
        if (!options?.preserveScroll && typeof window !== "undefined") {
          scrollWindowTo(0);
        }
        return;
      }
      const replace = Boolean(options?.replace);
      const nextPrev = replace ? prevRouteRef.current : current;

      if (typeof window !== "undefined") {
        scrollPositionsRef.current.set(activeKeyRef.current, window.scrollY);
      }
      routeRef.current = next;
      prevRouteRef.current = nextPrev;
      pendingActionRef.current = {
        type: replace ? "replace" : "push",
        preserveScroll: options?.preserveScroll,
      };
      restoringScrollRef.current = true;

      void rrNavigate(nextUrl, {
        replace,
        state: { prevRoute: nextPrev } satisfies RouteLocationState,
      });
    },
    [rrNavigate]
  );

  const goBack = useCallback(
    (fallback?: RemoteRoute) => {
      if (readRouterHistoryIdx() > 0) {
        if (typeof window !== "undefined") {
          scrollPositionsRef.current.set(activeKeyRef.current, window.scrollY);
        }
        pendingActionRef.current = { type: "pop" };
        restoringScrollRef.current = true;
        void rrNavigate(-1);
        return;
      }
      navigate(fallback ?? createHomeRoute(), { replace: true });
    },
    [navigate, rrNavigate]
  );

  const openSection = useCallback(
    (section: RemoteSection, feed: CatalogFeedKind = "douban_top250") => {
      if (section === "sniff") return navigate({ name: "sniff" });
      if (section === "history") return navigate({ name: "history" });
      navigate(createHomeRoute(feed, 1));
    },
    [navigate]
  );

  const openFeed = useCallback(
    (feed: CatalogFeedKind, page = 1) => navigate(createHomeRoute(feed, page)),
    [navigate]
  );

  const openSearch = useCallback(
    (
      query: string,
      tab: SearchSourceTab = "all",
      options?: { replace?: boolean; preserveScroll?: boolean }
    ) => {
      const q = query.trim();
      if (!q) return false;
      navigate(createSearchRoute(q, tab), options);
      return true;
    },
    [navigate]
  );

  const openDetail = useCallback(
    (card: CatalogCard, mode: CatalogResolveMode = "aggregate") =>
      navigate(detailCardToRoute(card, mode)),
    [navigate]
  );

  const openCatalogContext = useCallback(
    (ctx: PlaybackCatalogContext, options?: { replace?: boolean }) => {
      navigate(catalogContextToDetailRoute(ctx), options);
    },
    [navigate]
  );

  return {
    route,
    pathname: location.pathname,
    search: location.search,
    canGoBack,
    previousRoute,
    backLabel: getBackLabelForRoute(previousRoute),
    navigate,
    goBack,
    openSection,
    openFeed,
    openSearch,
    openDetail,
    openCatalogContext,
  };
}
