export type ThemeMode = "system" | "light" | "dark";

export interface NetworkCandidate {
  ip: string;
  interface: string;
  virtual: boolean;
}

export interface GatewayHealth {
  ok: boolean;
  version: string;
  lan_ip: string;
  base_url: string;
  log_file?: string;
}

export interface GatewayConfig {
  host: string;
  port: number;
  lan_ip: string;
  proxy_url: string;
  preferred_device_keywords: string[];
  torrserver_port: number;
  torrserver_cache_mb: number;
  ssdp_timeout: number;
  poll_interval_sec: number;
  catalog_4kvm_url?: string;
  catalog_cilixiong_url?: string;
}

export interface GatewayConfigResponse {
  config: GatewayConfig;
  resolved_lan_ip: string;
  base_url: string;
  network_candidates: NetworkCandidate[];
}

import type { PlaybackCatalogContext } from "./catalog/types";

export interface DlnaDevice {
  udn: string;
  name: string;
  model_name: string;
  manufacturer: string;
  location: string;
  ip: string;
  has_av_transport: boolean;
  has_rendering_control: boolean;
  preferred: boolean;
  manual?: boolean;
}

export interface DeviceCapabilities {
  device: DlnaDevice | null;
  summary: Record<string, boolean>;
  sink_count: number;
  sink: string[];
  source: string[];
}

export type MediaFormat =
  | "hls" | "mp4" | "mkv" | "flv" | "dash" | "blob_unresolved" | "other";

export type MediaSourceKind = "direct" | "blob_resolved" | "blob_only";

export interface MediaRequestHeaders {
  referer?: string;
  origin?: string;
  cookie?: string;
  userAgent?: string;
}

export interface MediaVariant {
  url: string;
  resolution?: string;
  height?: number;
  bandwidth?: number;
}

export interface SniffedMedia {
  id: string;
  url: string;
  title: string;
  format: MediaFormat;
  sourceKind: MediaSourceKind;
  mimeType?: string;
  sizeBytes?: number;
  durationSec?: number;
  resolution?: string;
  variants?: MediaVariant[];
  hasAntiLeech: boolean;
  headers: MediaRequestHeaders;
  isBlobBacked: boolean;
  blobHint?: string;
  fingerprint?: string;
  manifestText?: string;
  pageUrl: string;
  tabId: number;
  detectedAt: number;
}

export interface PageVideoSummary {
  hasVideoTag: boolean;
  hasBlobVideo: boolean;
  videoCount: number;
  durationSec?: number;
  resolution?: string;
  posterUrl?: string;
  isDrmSuspected?: boolean;
}

export type YouTubeQuality = "4k" | "1440p" | "1080p" | "720p" | "best";

export interface YouTubePageContext {
  videoId: string;
  url: string;
  title: string;
  channel?: string;
  thumbnailUrl: string;
  durationSec?: number;
  availableHeights?: number[];
}

export interface YouTubeSponsorSegment {
  start: number;
  end: number;
  category: string;
  uuid?: string;
  action_type?: string;
}

export interface YouTubeInspectResponse {
  video_id: string;
  url: string;
  title: string;
  uploader: string;
  duration: number;
  thumbnail: string;
  requested_quality?: string;
  resolution: string;
  height?: number | null;
  width?: number | null;
  fps?: number | null;
  is_adaptive?: boolean;
  video_codec?: string;
  audio_codec?: string;
  protocol?: string;
  container?: string;
  mime_type?: string;
  available_heights: number[];
  is_live?: boolean;
  sponsorblock_segments: YouTubeSponsorSegment[];
}

export type SubtitleMode = "auto" | "embedded" | "external_soft" | "burn_in" | "off";

export interface MagnetSubtitleTrack {
  id: string;
  name: string;
  lang?: string;
  kind: "embedded" | "external";
}

export interface MagnetFileItem {
  index: number;
  name: string;
  path: string;
  sizeBytes: number;
  durationSec?: number;
  subtitles?: MagnetSubtitleTrack[];
}

export interface MagnetCandidate {
  id: string;
  magnetUri: string;
  infoHash: string;
  displayName: string;
  sizeText?: string;
  source: "page" | "manual";
  files?: MagnetFileItem[];
}

export interface MagnetRuntimeStats {
  downloadSpeedBytes: number;
  peers: number;
  preloadPercent: number;
  activeFileIndex?: number;
}

export interface PlaybackMediaInfo {
  url: string;
  upstream_url?: string;
  title: string;
  source_type: string;
  mime_type?: string;
  subtitle_url?: string | null;
}

export interface StreamHealth {
  status: "healthy" | "buffering" | "slow" | "reconnecting" | "interrupted";
  session_id?: string;
  height?: number;
  available_heights?: number[];
  speed_ratio?: number | null;
  complete?: boolean;
  buffer_pct: number;
  buffer_sec?: number;
  prefetch_paused?: boolean;
  speed_bps: number;
  target_bps: number;
  reconnects: number;
  route: "direct" | "proxy";
  mode?: "hls" | "mkv";
  hint?: string | null;
}

export interface PlaybackStatus {
  connected: boolean;
  device: DlnaDevice | null;
  transport_state: string;
  position: number;
  duration: number;
  volume: number;
  muted: boolean;
  media: PlaybackMediaInfo;
  magnet_stats?: MagnetRuntimeStats | null;
  stream_health?: StreamHealth | null;
  catalog_context?: PlaybackCatalogContext | null;
  lan_ip: string;
  base_url: string;
  error: string | null;
}

export interface HistoryItem {
  id: string;
  url: string;
  title: string;
  source_type: string;
  position: number;
  duration: number;
  subtitle_url?: string | null;
  poster_url?: string | null;
  catalog_context?: PlaybackCatalogContext | null;
  extra?: Record<string, unknown>;
  updated_at: number;
}

export interface CastDirectPayload {
  url: string;
  title?: string;
  mime_type?: string;
  subtitle_url?: string | null;
  poster_url?: string | null;
  source_type?: string;
  start_position?: number;
  device_target?: string;
}

export interface CastProxyPayload {
  url: string;
  title?: string;
  mime_type?: string;
  headers: MediaRequestHeaders;
  format: MediaFormat;
  manifest_text?: string;
  subtitle_url?: string | null;
  poster_url?: string | null;
  start_position?: number | null;
  device_target?: string;
}

export interface CastYouTubePayload {
  url: string;
  resume_session_id?: string;
  client_elapsed_ms?: number;
  title?: string;
  poster_url?: string | null;
  quality: YouTubeQuality;
  sponsorblock: boolean;
  cookies_txt?: string;
  start_position?: number;
  device_target?: string;
}

export interface CastMagnetPayload {
  magnet_uri: string;
  title?: string;
  file_index?: number;
  subtitle_mode: SubtitleMode;
  subtitle_track_id?: string;
  poster_url?: string | null;
  start_position?: number;
  device_target?: string;
}

export interface TabSniffSnapshot {
  tabId: number;
  pageUrl: string;
  pageTitle: string;
  media: SniffedMedia[];
  magnets: MagnetCandidate[];
  youtube: YouTubePageContext | null;
  videoSummary: PageVideoSummary;
}

export type RemoteCommandType =
  | "play"
  | "pause"
  | "stop"
  | "seek"
  | "seek_relative"
  | "volume"
  | "mute";

export interface FloatingRemotePayload {
  visible: boolean;
  expanded: boolean;
  isOriginTab: boolean;
  status: PlaybackStatus | null;
  gatewayOnline: boolean;
}

export type CastJobKind =
  | "youtube"
  | "proxy"
  | "direct"
  | "magnet"
  | "test"
  | "resume";

export interface ActiveCastJob {
  id: string;
  kind: CastJobKind;
  targetKey: string;
  title: string;
  startedAt: number;
  stage: string;
  status: "casting" | "error";
  error?: string | null;
  tabId?: number;
  deviceKey?: string;
}

export interface TabCastSessionInfo {
  tabId: number;
  deviceKey: string;
  deviceName: string;
  visible: boolean;
  expanded: boolean;
  status: PlaybackStatus;
  gatewayOnline: boolean;
}

export type SniffInputKind = "youtube" | "magnet" | "direct_media" | "webpage";

export type SniffJobState =
  | "queued"
  | "running"
  | "auth_required"
  | "completed"
  | "failed"
  | "cancelled";

export interface SniffJobSnapshot {
  job_id: string;
  url: string;
  page_title: string;
  input_kind: SniffInputKind;
  status: SniffJobState;
  stage: string;
  error: string | null;
  auth_suspected: boolean;
  auth_hint: string | null;
  youtube: YouTubeInspectResponse | null;
  media: SniffedMedia[];
  magnets: MagnetCandidate[];
  video_summary: PageVideoSummary;
  created_at: number;
  updated_at: number;
}

export interface BrowserAuthStatus {
  window_open: boolean;
  target_url: string | null;
  has_profile: boolean;
  has_cookies_txt: boolean;
  chrome_available: boolean;
  updated_at: number;
}

export interface CastSniffMediaPayload {
  job_id: string;
  media_id: string;
  variant_url?: string;
  title?: string;
  poster_url?: string | null;
  start_position?: number;
  device_target?: string;
}
