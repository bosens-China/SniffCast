import type { TestCastMode } from "./constants";
import type { LocalCast, LocalPage, LocalQuery } from "./local/media";
import type {
  CatalogConnectivityResponse,
  CatalogDetailResponse,
  CatalogFeedKind,
  CatalogFeedResponse,
  CatalogPlaybackContextPayload,
  CatalogResolveParams,
  CatalogSearchHistoryResponse,
  CatalogSearchResponse,
  CatalogWatchedPayload,
  CatalogWatchedProgress,
  CatalogYouTubePageResponse,
  PlaybackCatalogContext,
  TorrServerStatus,
} from "./catalog/types";
import type { PowerSchedulePayload, PowerStatus } from "./power/types";
import type {
  BrowserAuthStatus,
  CastDirectPayload,
  CastJobKind,
  CastMagnetPayload,
  CastProxyPayload,
  CastSniffMediaPayload,
  CastYouTubePayload,
  DeviceCapabilities,
  DlnaDevice,
  GatewayConfigResponse,
  GatewayHealth,
  HistoryItem,
  MagnetFileItem,
  PlaybackStatus,
  RemoteCommandType,
  SniffJobSnapshot,
  YouTubeInspectResponse,
  YouTubeQuality,
} from "./types";

export const DEFAULT_GATEWAY_URL = "http://127.0.0.1:8000";

/** Trim whitespace and trailing slashes from a gateway base URL ("" means same-origin). */
export function normalizeGatewayUrl(url: string | null | undefined): string {
  return (url ?? "").trim().replace(/\/+$/, "");
}

export function isLoopbackGatewayUrl(rawUrl: string): boolean {
  try {
    const parsed = new URL(rawUrl.trim());
    if (parsed.protocol !== "http:") {
      return false;
    }
    const host = parsed.hostname.toLowerCase();
    return host === "127.0.0.1" || host === "localhost" || host === "::1" || host === "[::1]";
  } catch {
    return false;
  }
}

export class GatewayError extends Error {
  status: number;
  constructor(message: string, status = 0) {
    super(message);
    this.name = "GatewayError";
    this.status = status;
  }
}

export interface DeviceListResponse {
  devices: DlnaDevice[];
  selected: DlnaDevice | null;
  connected: boolean;
  locked_single_device?: boolean;
}

export interface GatewayConfigPatch {
  lan_ip?: string;
  proxy_url?: string;
  torrserver_cache_mb?: number;
  ssdp_timeout?: number;
  catalog_4kvm_url?: string;
  catalog_cilixiong_url?: string;
}

type JsonBody = Record<string, unknown>;

function withDeviceTarget<T extends object>(body: T, deviceTarget?: string): T {
  return deviceTarget ? { ...body, device_target: deviceTarget } : body;
}

/**
 * Typed HTTP client for the local SniffCast gateway.
 * Pass `""` as base URL for same-origin requests (LAN web remote served by the gateway).
 */
export class GatewayClient {
  private baseUrl: string;

  constructor(baseUrl: string = DEFAULT_GATEWAY_URL) {
    this.baseUrl = normalizeGatewayUrl(baseUrl);
  }

  setBaseUrl(url: string) {
    this.baseUrl = normalizeGatewayUrl(url);
  }

  getBaseUrl(): string {
    return this.baseUrl;
  }

  private describeTarget(): string {
    if (this.baseUrl) return this.baseUrl;
    return typeof location !== "undefined" ? location.origin : "same-origin";
  }

  private getRequestTimeoutMs(path: string): number {
    if (
      path.startsWith("/api/cast/") ||
      path.startsWith("/api/sniff/") ||
      path.startsWith("/api/youtube/inspect") ||
      path.startsWith("/api/magnet/inspect")
    ) {
      return 35_000;
    }
    if (path.startsWith("/api/catalog/") || path.startsWith("/api/local/")) {
      return 25_000;
    }
    return 12_000;
  }

  private async request<T>(path: string, init?: RequestInit): Promise<T> {
    const controller = new AbortController();
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, this.getRequestTimeoutMs(path));

    const externalSignal = init?.signal;
    const onExternalAbort = () => controller.abort();
    if (externalSignal) {
      if (externalSignal.aborted) {
        controller.abort();
      } else {
        externalSignal.addEventListener("abort", onExternalAbort, { once: true });
      }
    }

    let res: Response;
    try {
      res = await fetch(`${this.baseUrl}${path}`, {
        headers: {
          "Content-Type": "application/json",
          ...(init?.headers || {}),
        },
        ...init,
        signal: controller.signal,
      });
    } catch {
      if (timedOut) {
        throw new GatewayError("本地网关响应超时，请检查后端服务是否正常运行", 408);
      }
      throw new GatewayError(
        `无法连接本地网关 (${this.describeTarget()})，请确认 SniffCast 后端已启动`,
        0
      );
    } finally {
      clearTimeout(timer);
      externalSignal?.removeEventListener("abort", onExternalAbort);
    }

    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new GatewayError(
        (data as { detail?: string }).detail || `网关错误 HTTP ${res.status}`,
        res.status
      );
    }
    return data as T;
  }

  private post<T>(path: string, body?: JsonBody): Promise<T> {
    return this.request<T>(path, {
      method: "POST",
      ...(body && Object.keys(body).length > 0 ? { body: JSON.stringify(body) } : {}),
    });
  }

  private control(action: string, fields: JsonBody, deviceTarget?: string) {
    return this.post<PlaybackStatus>(
      `/api/control/${action}`,
      withDeviceTarget(fields, deviceTarget)
    );
  }

  health() { return this.request<GatewayHealth>("/api/health"); }
  getConfig() { return this.request<GatewayConfigResponse>("/api/config"); }
  updateConfig(patch: GatewayConfigPatch) { return this.post<GatewayConfigResponse>("/api/config", { ...patch }); }
  listDevices() { return this.request<DeviceListResponse>("/api/devices"); }
  scanDevices(timeout?: number, options?: { auto?: boolean }) {
    const q = [timeout ? `timeout=${timeout}` : "", options?.auto ? "auto=true" : ""].filter(Boolean).join("&");
    return this.post<DeviceListResponse>(`/api/devices/scan${q ? `?${q}` : ""}`);
  }
  addDevice(target: string) { return this.post<DeviceListResponse & { device: DlnaDevice }>("/api/devices/add", { target }); }
  removeDevice(target: string) { return this.post<DeviceListResponse & { ok: boolean }>("/api/devices/remove", { target }); }
  selectDevice(target: string) { return this.post<{ selected: DlnaDevice; status: PlaybackStatus }>("/api/devices/select", { target }); }
  getCapabilities(refresh = false) { return this.request<DeviceCapabilities>(`/api/devices/capabilities?refresh=${refresh}`); }
  getStatus(deviceTarget?: string) {
    const qs = deviceTarget ? `?device=${encodeURIComponent(deviceTarget)}` : "";
    return this.request<PlaybackStatus>(`/api/status${qs}`);
  }
  castDirect(payload: CastDirectPayload) { return this.post<PlaybackStatus>("/api/cast/url", { ...payload }); }
  castLocal(payload: LocalCast) { return this.post<PlaybackStatus>("/api/cast/local", { ...payload }); }
  browseLocal(query: LocalQuery) { return this.post<LocalPage>("/api/local/browse", { ...query }); }
  changeShare(action: "add" | "remove", value: string) { return this.post<{ ok: boolean }>("/api/local/share", { action, value }); }
  castProxy(payload: CastProxyPayload) { return this.post<PlaybackStatus>("/api/cast/proxy", { ...payload }); }
  castYouTube(payload: CastYouTubePayload) { return this.post<PlaybackStatus>("/api/cast/youtube", { ...payload }); }
  castMagnet(payload: CastMagnetPayload) { return this.post<PlaybackStatus>("/api/cast/magnet", { ...payload }); }
  castTest(mode: TestCastMode = "mp4", deviceTarget?: string) {
    return this.post<PlaybackStatus>("/api/cast/test", withDeviceTarget({ mode }, deviceTarget));
  }

  /** Dispatch a cast job by kind; shared by the background worker and the popup fallback. */
  castJob(kind: CastJobKind, payload: JsonBody, deviceTarget?: string) {
    const target =
      deviceTarget ||
      (typeof payload.device_target === "string" ? payload.device_target : undefined);
    switch (kind) {
      case "youtube":
        return this.castYouTube(
          withDeviceTarget(
            {
              ...(payload as Partial<CastYouTubePayload>),
              url: String(payload.url || ""),
              title: typeof payload.title === "string" ? payload.title : undefined,
              quality: (payload.quality as YouTubeQuality) || "best",
              sponsorblock:
                typeof payload.sponsorblock === "boolean" ? payload.sponsorblock : true,
            },
            target
          )
        );
      case "proxy":
        return this.castProxy(withDeviceTarget(payload as unknown as CastProxyPayload, target));
      case "direct":
      case "resume":
        return this.castDirect(withDeviceTarget(payload as unknown as CastDirectPayload, target));
      case "magnet":
        return this.castMagnet(withDeviceTarget(payload as unknown as CastMagnetPayload, target));
      case "local":
        return this.castLocal(withDeviceTarget(payload as unknown as LocalCast, target));
      case "test":
        return this.castTest(
          payload.mode === "mp4_ext_srt" || payload.mode === "mkv_softsub"
            ? payload.mode
            : "mp4",
          target
        );
      default:
        return Promise.reject(new Error(`Unsupported cast job kind: ${String(kind)}`));
    }
  }

  inspectYouTube(payload: {
    url: string;
    quality?: YouTubeQuality;
    sponsorblock?: boolean;
    cookies_txt?: string | null;
  }) {
    return this.post<YouTubeInspectResponse>("/api/youtube/inspect", { ...payload });
  }

  inspectMagnet(magnetUri: string) {
    return this.post<{ info_hash: string; title: string; files: MagnetFileItem[] }>(
      "/api/magnet/inspect",
      { magnet_uri: magnetUri }
    );
  }

  getTorrServerStatus() {
    return this.request<TorrServerStatus>("/api/magnet/torrserver/status");
  }

  installTorrServer() {
    return this.post<TorrServerStatus>("/api/magnet/torrserver/install");
  }

  play(deviceTarget?: string) { return this.control("play", {}, deviceTarget); }
  pause(deviceTarget?: string) { return this.control("pause", {}, deviceTarget); }
  stop(deviceTarget?: string) { return this.control("stop", {}, deviceTarget); }
  seek(seconds: number, deviceTarget?: string) { return this.control("seek", { seconds }, deviceTarget); }
  seekRelative(delta: number, deviceTarget?: string) { return this.control("seek_relative", { delta }, deviceTarget); }
  setVolume(volume: number, deviceTarget?: string) { return this.control("volume", { volume }, deviceTarget); }
  setMute(muted: boolean, deviceTarget?: string) { return this.control("mute", { muted }, deviceTarget); }

  /** Map a floating-remote command onto the matching control endpoint. */
  sendCommand(command: RemoteCommandType, value?: number | boolean, deviceTarget?: string) {
    switch (command) {
      case "play":
      case "pause":
      case "stop":
        return this.control(command, {}, deviceTarget);
      case "seek":
        return this.seek(Number(value ?? 0), deviceTarget);
      case "seek_relative":
        return this.seekRelative(Number(value ?? 0), deviceTarget);
      case "volume":
        return this.setVolume(Number(value ?? 0), deviceTarget);
      case "mute":
        return this.setMute(Boolean(value), deviceTarget);
      default:
        return Promise.reject(new Error(`Unsupported remote command: ${String(command)}`));
    }
  }

  createSniffJob(payload: { url: string; force_browser?: boolean }) {
    return this.post<SniffJobSnapshot>("/api/sniff/jobs", { ...payload });
  }

  getSniffJob(jobId: string) {
    return this.request<SniffJobSnapshot>(`/api/sniff/jobs/${encodeURIComponent(jobId)}`);
  }

  cancelSniffJob(jobId: string) {
    return this.post<SniffJobSnapshot>(`/api/sniff/jobs/${encodeURIComponent(jobId)}/cancel`);
  }

  castSniffMedia(payload: CastSniffMediaPayload) {
    return this.post<PlaybackStatus>("/api/sniff/cast", { ...payload });
  }

  getBrowserAuthStatus() {
    return this.request<BrowserAuthStatus>("/api/sniff/auth/status");
  }

  openBrowserAuth(url?: string) {
    return this.post<BrowserAuthStatus>("/api/sniff/auth/open", { url });
  }

  completeBrowserAuth() {
    return this.post<BrowserAuthStatus>("/api/sniff/auth/complete");
  }

  clearBrowserAuth() {
    return this.post<BrowserAuthStatus>("/api/sniff/auth/clear");
  }

  listHistory() { return this.request<{ items: HistoryItem[] }>("/api/history"); }
  clearHistory() { return this.request<{ ok: boolean; items: HistoryItem[] }>("/api/history", { method: "DELETE" }); }
  deleteHistory(id: string) {
    return this.request<{ ok: boolean }>(`/api/history/${encodeURIComponent(id)}`, { method: "DELETE" });
  }

  checkCatalogConnectivity() { return this.request<CatalogConnectivityResponse>("/api/catalog/connectivity"); }
  getCatalogFeed(feed: CatalogFeedKind = "douban_top250", page = 1, refresh = false) {
    const qs = new URLSearchParams({ feed, page: String(page), ...(refresh ? { refresh: "true" } : {}) });
    return this.request<CatalogFeedResponse>(`/api/catalog/feed?${qs.toString()}`);
  }

  searchCatalog(query: string) {
    return this.request<CatalogSearchResponse>(`/api/catalog/search?${new URLSearchParams({ q: query.trim() })}`);
  }

  searchCatalogYouTube(query: string, offset = 0, limit = 18) {
    const qs = new URLSearchParams({ q: query.trim(), offset: String(offset), limit: String(limit) });
    return this.request<CatalogYouTubePageResponse>(`/api/catalog/search/youtube?${qs.toString()}`);
  }
  listSearchHistory() { return this.request<CatalogSearchHistoryResponse>("/api/catalog/search-history"); }
  deleteSearchHistory(query?: string) {
    const qs = query?.trim() ? `?${new URLSearchParams({ q: query.trim() })}` : "";
    return this.request<CatalogSearchHistoryResponse>(`/api/catalog/search-history${qs}`, { method: "DELETE" });
  }

  resolveCatalogItem(params: CatalogResolveParams) {
    const qs = new URLSearchParams();
    if (params.title) qs.set("title", params.title);
    if (params.source) qs.set("source", params.source);
    if (params.detail_url) qs.set("detail_url", params.detail_url);
    if (params.year) qs.set("year", params.year);
    if (params.rating) qs.set("rating", params.rating);
    if (params.poster_url) qs.set("poster_url", params.poster_url);
    if (params.mode) qs.set("mode", params.mode);
    return this.request<CatalogDetailResponse>(`/api/catalog/resolve?${qs.toString()}`);
  }

  markCatalogEpisodeWatched(payload: CatalogWatchedPayload) {
    return this.post<CatalogWatchedProgress>("/api/catalog/watched", { ...payload });
  }
  setCatalogPlaybackContext(payload: CatalogPlaybackContextPayload) {
    return this.post<{ ok: boolean; catalog_context: PlaybackCatalogContext }>(
      "/api/catalog/playback-context", { ...payload }
    );
  }

  getPowerStatus() { return this.request<PowerStatus>("/api/power/status"); }
  scheduleHostPower(payload: PowerSchedulePayload) {
    return this.post<PowerStatus>("/api/power/schedule", { ...payload });
  }
  cancelHostPower() { return this.post<PowerStatus>("/api/power/cancel"); }
}
