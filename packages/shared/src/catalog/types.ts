export type CatalogFeedKind =
  | "douban_top250"
  | "imdb_top250"
  | "monthly_hot"
  | "hot"
  | "latest_movies"
  | "latest_tv";

export type CatalogResolveMode = "aggregate" | "source_only";

export type CatalogSourceKind = "4kvm" | "cilixiong";

export type CatalogMediaKind = "movie" | "drama" | "unknown";

export interface CatalogCard {
  id: string;
  source: CatalogSourceKind;
  title: string;
  year: string;
  rating: string;
  badge: string;
  poster_url: string;
  detail_url: string;
  media_kind: CatalogMediaKind;
}

export interface CatalogMagnetItem {
  uri: string;
  info_hash: string;
  display_name: string;
  size_label: string;
}

export interface CatalogYouTubeItem {
  id: string;
  title: string;
  channel: string;
  duration_sec: number;
  view_count: number;
  thumbnail_url: string;
  url: string;
  is_playlist: boolean;
  playlist_count: number;
}

export interface CatalogEpisodeItem {
  id: string;
  season: number;
  episode: number;
  label: string;
  url: string;
}

export interface CatalogWatchedProgress {
  series_key: string;
  watched_urls: string[];
  last_episode_url: string;
  last_episode_label: string;
  updated_at: number;
}

export interface CatalogWatchedPayload {
  series_key: string;
  episode_url: string;
  episode_label?: string;
  watched?: boolean;
}

export interface PlaybackCatalogContext {
  source: CatalogSourceKind | "";
  detail_url: string;
  title: string;
  year: string;
  rating: string;
  poster_url: string;
  media_kind: CatalogMediaKind;
  badge: string;
  series_key: string;
  episode_url: string;
  episode_label: string;
  episode_index: number;
  total_episodes: number;
}

export interface CatalogPlaybackContextPayload {
  media_url: string;
  source?: CatalogSourceKind | "";
  detail_url?: string;
  title?: string;
  year?: string;
  rating?: string;
  poster_url?: string;
  media_kind?: CatalogMediaKind;
  badge?: string;
  series_key?: string;
  episodes?: CatalogEpisodeItem[];
  episode_index?: number;
  episode_url?: string;
  episode_label?: string;
  device_target?: string;
}

export interface CatalogFeedResponse {
  feed: CatalogFeedKind;
  page: number;
  total_pages?: number;
  has_more: boolean;
  items: CatalogCard[];
  cached: boolean;
  error: string | null;
  torrserver_available: boolean;
}

export interface CatalogSearchResponse {
  query: string;
  online_items: CatalogCard[];
  magnet_items: CatalogCard[];
  youtube_items: CatalogYouTubeItem[];
  youtube_has_more?: boolean;
  errors: Record<string, string>;
  torrserver_available: boolean;
}

export interface CatalogYouTubePageResponse {
  query: string;
  offset: number;
  limit: number;
  items: CatalogYouTubeItem[];
  has_more: boolean;
  error: string | null;
}

export interface CatalogSearchHistoryItem {
  query: string;
  updated_at: number;
}

export interface CatalogSearchHistoryResponse {
  items: CatalogSearchHistoryItem[];
}

export interface CatalogDetailResponse {
  title: string;
  year: string;
  rating: string;
  poster_url: string;
  series_key: string;
  media_kind: CatalogMediaKind;
  synopsis: string;
  release_date: string;
  aliases: string;
  cast: string[];
  tags: string[];
  episodes: CatalogEpisodeItem[];
  seasons: number[];
  watched_episode_urls: string[];
  last_watched_episode_url: string;
  last_watched_episode_label: string;
  online_items: CatalogCard[];
  magnet_links: CatalogMagnetItem[];
  errors: Record<string, string>;
  torrserver_available: boolean;
}

export interface CatalogResolveParams {
  title: string;
  source?: CatalogSourceKind | "";
  detail_url?: string;
  year?: string;
  rating?: string;
  poster_url?: string;
  mode?: CatalogResolveMode;
}

export type TorrServerInstallState =
  | "not_installed"
  | "installing"
  | "starting"
  | "ready"
  | "error"
  | "unsupported";

export interface TorrServerStatus {
  status: TorrServerInstallState;
  installed: boolean;
  running: boolean;
  supported: boolean;
  platform_key: string;
  platform_label: string;
  asset_name: string;
  version: string;
  stage: string;
  downloaded_bytes: number;
  total_bytes: number;
  progress_pct: number;
  error: string | null;
}

export type CatalogConnectivitySourceId = "4kvm" | "cilixiong" | "youtube";

export interface CatalogSiteConnectivityStatus {
  id: CatalogConnectivitySourceId;
  label: string;
  url: string;
  ok: boolean;
  status_code: number | null;
  latency_ms: number | null;
  route: "direct" | "proxy";
  error: string | null;
}

export interface CatalogConnectivityResponse {
  checked_at: number;
  system_proxy: string | null;
  all_ok: boolean;
  sources: CatalogSiteConnectivityStatus[];
}
