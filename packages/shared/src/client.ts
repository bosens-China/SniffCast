import type {
  CastDirectPayload,
  CastMagnetPayload,
  CastProxyPayload,
  CastYouTubePayload,
  DeviceCapabilities,
  DlnaDevice,
  GatewayConfigResponse,
  GatewayHealth,
  HistoryItem,
  MagnetFileItem,
  PlaybackStatus,
  YouTubeInspectResponse,
  YouTubeQuality,
} from "./types";

export function isLoopbackGatewayUrl(rawUrl: string): boolean {
  try {
    const parsed = new URL(rawUrl.trim());
    if (parsed.protocol !== "http:") {
      return false;
    }
    const host = parsed.hostname.toLowerCase();
    return (
      host === "127.0.0.1" ||
      host === "localhost" ||
      host === "::1" ||
      host === "[::1]"
    );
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

export class GatewayClient {
  private baseUrl: string;

  constructor(baseUrl = "http://127.0.0.1:8000") {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
  }

  setBaseUrl(url: string) {
    this.baseUrl = url.replace(/\/+$/, "");
  }

  getBaseUrl(): string {
    return this.baseUrl;
  }

  private getRequestTimeoutMs(path: string): number {
    if (
      path.startsWith("/api/cast/") ||
      path.startsWith("/api/youtube/inspect") ||
      path.startsWith("/api/magnet/inspect")
    ) {
      return 35_000;
    }
    return 12_000;
  }

  private async request<T>(path: string, init?: RequestInit): Promise<T> {
    const timeoutMs = this.getRequestTimeoutMs(path);
    const controller = new AbortController();
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeoutMs);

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
        throw new GatewayError(
          "本地网关响应超时，请检查后端服务是否正常运行",
          408
        );
      }
      throw new GatewayError(
        `无法连接本地网关 (${this.baseUrl})，请确认 SniffCast 后端已启动`,
        0
      );
    } finally {
      clearTimeout(timer);
      if (externalSignal) {
        externalSignal.removeEventListener("abort", onExternalAbort);
      }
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

  health() {
    return this.request<GatewayHealth>("/api/health");
  }

  getConfig() {
    return this.request<GatewayConfigResponse>("/api/config");
  }

  updateConfig(patch: {
    lan_ip?: string;
    proxy_url?: string;
    torrserver_cache_mb?: number;
    ssdp_timeout?: number;
  }) {
    return this.request<GatewayConfigResponse>("/api/config", {
      method: "POST",
      body: JSON.stringify(patch),
    });
  }

  listDevices() {
    return this.request<{
      devices: DlnaDevice[];
      selected: DlnaDevice | null;
      connected: boolean;
      locked_single_device?: boolean;
    }>("/api/devices");
  }

  scanDevices(timeout?: number) {
    const qs = timeout ? `?timeout=${timeout}` : "";
    return this.request<{
      devices: DlnaDevice[];
      selected: DlnaDevice | null;
      connected: boolean;
      locked_single_device?: boolean;
    }>(`/api/devices/scan${qs}`, { method: "POST" });
  }

  addDevice(target: string) {
    return this.request<{
      device: DlnaDevice;
      devices: DlnaDevice[];
      selected: DlnaDevice | null;
      connected?: boolean;
      locked_single_device?: boolean;
    }>("/api/devices/add", {
      method: "POST",
      body: JSON.stringify({ target }),
    });
  }

  removeDevice(target: string) {
    return this.request<{
      ok: boolean;
      devices: DlnaDevice[];
      selected: DlnaDevice | null;
      connected?: boolean;
      locked_single_device?: boolean;
    }>("/api/devices/remove", {
      method: "POST",
      body: JSON.stringify({ target }),
    });
  }

  selectDevice(target: string) {
    return this.request<{ selected: DlnaDevice; status: PlaybackStatus }>(
      "/api/devices/select",
      {
        method: "POST",
        body: JSON.stringify({ target }),
      }
    );
  }

  getCapabilities(refresh = false) {
    return this.request<DeviceCapabilities>(
      `/api/devices/capabilities?refresh=${refresh}`
    );
  }

  getStatus(deviceTarget?: string) {
    const qs = deviceTarget
      ? `?device=${encodeURIComponent(deviceTarget)}`
      : "";
    return this.request<PlaybackStatus>(`/api/status${qs}`);
  }

  castDirect(payload: CastDirectPayload) {
    return this.request<PlaybackStatus>("/api/cast/url", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  castProxy(payload: CastProxyPayload) {
    return this.request<PlaybackStatus>("/api/cast/proxy", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  castYouTube(payload: CastYouTubePayload) {
    return this.request<PlaybackStatus>("/api/cast/youtube", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  inspectYouTube(payload: {
    url: string;
    quality?: YouTubeQuality;
    sponsorblock?: boolean;
    cookies_txt?: string | null;
  }): Promise<YouTubeInspectResponse> {
    return this.request<YouTubeInspectResponse>("/api/youtube/inspect", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  inspectMagnet(magnetUri: string) {
    return this.request<{
      info_hash: string;
      title: string;
      files: MagnetFileItem[];
    }>("/api/magnet/inspect", {
      method: "POST",
      body: JSON.stringify({ magnet_uri: magnetUri }),
    });
  }

  castMagnet(payload: CastMagnetPayload) {
    return this.request<PlaybackStatus>("/api/cast/magnet", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  castTest(
    mode: "mp4" | "mp4_ext_srt" | "mkv_softsub" = "mp4",
    deviceTarget?: string
  ) {
    return this.request<PlaybackStatus>("/api/cast/test", {
      method: "POST",
      body: JSON.stringify(
        deviceTarget ? { mode, device_target: deviceTarget } : { mode }
      ),
    });
  }

  play(deviceTarget?: string) {
    return this.request<PlaybackStatus>("/api/control/play", {
      method: "POST",
      ...(deviceTarget
        ? { body: JSON.stringify({ device_target: deviceTarget }) }
        : {}),
    });
  }

  pause(deviceTarget?: string) {
    return this.request<PlaybackStatus>("/api/control/pause", {
      method: "POST",
      ...(deviceTarget
        ? { body: JSON.stringify({ device_target: deviceTarget }) }
        : {}),
    });
  }

  stop(deviceTarget?: string) {
    return this.request<PlaybackStatus>("/api/control/stop", {
      method: "POST",
      ...(deviceTarget
        ? { body: JSON.stringify({ device_target: deviceTarget }) }
        : {}),
    });
  }

  seek(seconds: number, deviceTarget?: string) {
    return this.request<PlaybackStatus>("/api/control/seek", {
      method: "POST",
      body: JSON.stringify(
        deviceTarget ? { seconds, device_target: deviceTarget } : { seconds }
      ),
    });
  }

  seekRelative(delta: number, deviceTarget?: string) {
    return this.request<PlaybackStatus>("/api/control/seek_relative", {
      method: "POST",
      body: JSON.stringify(
        deviceTarget ? { delta, device_target: deviceTarget } : { delta }
      ),
    });
  }

  setVolume(volume: number, deviceTarget?: string) {
    return this.request<PlaybackStatus>("/api/control/volume", {
      method: "POST",
      body: JSON.stringify(
        deviceTarget ? { volume, device_target: deviceTarget } : { volume }
      ),
    });
  }

  setMute(muted: boolean, deviceTarget?: string) {
    return this.request<PlaybackStatus>("/api/control/mute", {
      method: "POST",
      body: JSON.stringify(
        deviceTarget ? { muted, device_target: deviceTarget } : { muted }
      ),
    });
  }

  listHistory() {
    return this.request<{ items: HistoryItem[] }>("/api/history");
  }

  deleteHistory(id: string) {
    return this.request<{ ok: boolean }>(`/api/history/${id}`, {
      method: "DELETE",
    });
  }
}
