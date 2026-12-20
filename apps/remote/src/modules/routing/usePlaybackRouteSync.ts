import { useCallback, useEffect, useRef } from "react";
import type {
  CatalogCard,
  CatalogDetailResponse,
  CatalogEpisodeItem,
  PlaybackCatalogContext,
  PlaybackStatus,
} from "@sniffcast/shared";
import { remoteApi } from "@/modules/hooks/client";
import { hasActivePlayback } from "@/modules/sniff/helpers";
import type { DetailRoute, RemoteRoute } from "./routes";

const AUTO_RESUME_STORAGE_KEY = "sniffcast:auto_resumed_ctx";

function readAutoResumedKey(): string {
  try {
    return window.sessionStorage.getItem(AUTO_RESUME_STORAGE_KEY) || "";
  } catch {
    return "";
  }
}

function writeAutoResumedKey(key: string): void {
  try {
    if (key) {
      window.sessionStorage.setItem(AUTO_RESUME_STORAGE_KEY, key);
    } else {
      window.sessionStorage.removeItem(AUTO_RESUME_STORAGE_KEY);
    }
  } catch {
    // Ignore storage restrictions
  }
}

export function buildPlaybackContextKey(
  status: PlaybackStatus | null
): string {
  const ctx = status?.catalog_context;
  if (!ctx || (!ctx.detail_url && !ctx.title)) return "";
  return `${ctx.series_key || ctx.detail_url || ctx.title}|${ctx.source}`;
}

interface UsePlaybackRouteSyncOptions {
  route: RemoteRoute;
  pathname: string;
  search: string;
  status: PlaybackStatus | null;
  openCatalogContext: (ctx: PlaybackCatalogContext, options?: { replace?: boolean }) => void;
}

export function usePlaybackRouteSync({
  route,
  pathname,
  search,
  status,
  openCatalogContext,
}: UsePlaybackRouteSyncOptions) {
  const autoResumedRef = useRef<string>(readAutoResumedKey());
  const activePlayback = hasActivePlayback(status);
  const activeContext = activePlayback ? (status?.catalog_context ?? null) : null;
  const activeContextKey = activePlayback ? buildPlaybackContextKey(status) : "";

  // Record current playback context as seen when the user is already viewing its detail page
  useEffect(() => {
    if (route.name === "detail" && activeContextKey) {
      autoResumedRef.current = activeContextKey;
      writeAutoResumedKey(activeContextKey);
    }
  }, [route.name, activeContextKey]);

  // Clear stored guard once playback fully stops so the next watch session can auto-resume again
  useEffect(() => {
    if (!activePlayback && autoResumedRef.current) {
      autoResumedRef.current = "";
      writeAutoResumedKey("");
    }
  }, [activePlayback]);

  // On fresh root "/" entry while a movie/series is playing, jump straight to its detail/episode page
  useEffect(() => {
    const cleanPath = (pathname || "/").replace(/\/+$/, "") || "/";
    if (cleanPath !== "/" || search) return;
    if (!activeContext || !activeContextKey) return;
    if (autoResumedRef.current === activeContextKey) return;

    autoResumedRef.current = activeContextKey;
    writeAutoResumedKey(activeContextKey);
    openCatalogContext(activeContext, { replace: true });
  }, [pathname, search, activeContext, activeContextKey, openCatalogContext]);

  const syncEpisodePlaybackContext = useCallback(
    (params: {
      status: PlaybackStatus;
      detailRoute: DetailRoute | null;
      detail: CatalogDetailResponse | null;
      episode: CatalogEpisodeItem;
      episodes: CatalogEpisodeItem[];
      seriesTitle: string;
      posterUrl: string;
      seriesKey: string;
    }) => {
      const mediaUrl = params.status.media?.url?.trim();
      if (!mediaUrl) return;
      const episodeIndex = params.episodes.findIndex((ep) => ep.url === params.episode.url);
      void remoteApi
        .setCatalogPlaybackContext({
          media_url: mediaUrl,
          source: params.detailRoute?.source || "4kvm",
          detail_url: params.detailRoute?.detailUrl || "",
          title: params.seriesTitle || params.detail?.title || params.detailRoute?.title || "",
          year: params.detail?.year || params.detailRoute?.year || "",
          rating: params.detail?.rating || params.detailRoute?.rating || "",
          poster_url: params.posterUrl || params.detail?.poster_url || params.detailRoute?.posterUrl || "",
          media_kind: "drama",
          badge: params.detailRoute?.badge || "",
          series_key: params.seriesKey || params.detail?.series_key || "",
          episodes: params.episodes,
          episode_index: episodeIndex,
          episode_url: params.episode.url,
          episode_label: params.episode.label,
        })
        .catch(() => {});
    },
    []
  );

  const syncCardPlaybackContext = useCallback(
    (params: {
      status: PlaybackStatus;
      card?: CatalogCard | null;
      detailRoute?: DetailRoute | null;
      detail?: CatalogDetailResponse | null;
    }) => {
      const mediaUrl = params.status.media?.url?.trim();
      if (!mediaUrl) return;
      const detailUrl = params.detailRoute?.detailUrl || params.card?.detail_url || "";
      const title =
        params.detail?.title || params.detailRoute?.title || params.card?.title || "";
      if (!detailUrl && !title) return;
      void remoteApi
        .setCatalogPlaybackContext({
          media_url: mediaUrl,
          source: params.detailRoute?.source || params.card?.source || "",
          detail_url: detailUrl,
          title,
          year: params.detail?.year || params.detailRoute?.year || params.card?.year || "",
          rating: params.detail?.rating || params.detailRoute?.rating || params.card?.rating || "",
          poster_url:
            params.detail?.poster_url || params.detailRoute?.posterUrl || params.card?.poster_url || "",
          media_kind:
            params.detail?.media_kind || params.detailRoute?.mediaKind || params.card?.media_kind || "movie",
          badge: params.detailRoute?.badge || params.card?.badge || "",
          series_key: params.detail?.series_key || "",
        })
        .catch(() => {});
    },
    []
  );

  return {
    activeContext,
    playingEpisodeUrl: activeContext?.episode_url || null,
    syncEpisodePlaybackContext,
    syncCardPlaybackContext,
  };
}
