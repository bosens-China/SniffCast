export type CatalogFeedKind = "douban_top250" | "hot";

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
  errors: Record<string, string>;
  torrserver_available: boolean;
}

export interface CatalogDetailResponse {
  title: string;
  year: string;
  rating: string;
  poster_url: string;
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
