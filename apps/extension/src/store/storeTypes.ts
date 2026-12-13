import type {
  ActiveCastJob,
  DeviceCapabilities,
  DlnaDevice,
  GatewayConfigResponse,
  HistoryItem,
  MagnetFileItem,
  PlaybackStatus,
  SniffedMedia,
  SubtitleMode,
  TabCastSessionInfo,
  TabSniffSnapshot,
  ThemeMode,
  YouTubeQuality,
} from "@sniffcast/shared";

export type MainTab = "sniff" | "magnet";
export type AppSurface = "popup" | "sidepanel";

export interface ToastMessage {
  id: number;
  text: string;
  tone: "info" | "loading" | "success" | "error";
}

export interface StartCastResponse {
  ok: boolean;
  status?: PlaybackStatus;
  job?: ActiveCastJob;
  deduped?: boolean;
  error?: string;
}

export interface AppState {
  initialized: boolean;
  surface: AppSurface;
  checkingGateway: boolean;
  gatewayUrl: string;
  gatewayOnline: boolean;
  gatewayError: string | null;
  mockMode: boolean;
  theme: ThemeMode;
  activeTab: MainTab;
  settingsOpen: boolean;
  onCastSuccess: (() => void) | null;

  devices: DlnaDevice[];
  selectedDevice: DlnaDevice | null;
  tabDeviceSelections: Record<number, string>;
  lockedSingleDevice: boolean;
  scanning: boolean;
  capabilities: DeviceCapabilities | null;
  loadingCaps: boolean;
  gatewayConfig: GatewayConfigResponse | null;

  status: PlaybackStatus | null;
  tabCastSessions: TabCastSessionInfo[];
  history: HistoryItem[];
  tabSnapshot: TabSniffSnapshot | null;

  busyAction: string | null;
  activeCastJob: ActiveCastJob | null;
  magnetFilesByHash: Record<string, MagnetFileItem[]>;
  youtubeHeightsById: Record<string, number[]>;
  inspectingYouTubeId: string | null;
  toast: ToastMessage | null;

  // Actions
  init: () => Promise<void>;
  setSurface: (surface: AppSurface) => void;
  setOnCastSuccess: (handler: (() => void) | null) => void;
  setActiveTab: (tab: MainTab) => void;
  setSettingsOpen: (open: boolean) => void;
  setTheme: (mode: ThemeMode) => Promise<void>;
  cycleTheme: () => Promise<void>;
  setGatewayUrl: (url: string) => Promise<void>;
  setMockMode: (enabled: boolean) => Promise<void>;
  showToast: (
    text: string,
    tone?: "info" | "loading" | "success" | "error"
  ) => void;

  syncActiveCastJob: () => Promise<void>;
  syncTabCastSessions: () => Promise<void>;
  handleCastSessionsUpdated: (sessions: TabCastSessionInfo[]) => void;
  handleCastJobUpdated: (msg: {
    job?: ActiveCastJob | null;
    status?: PlaybackStatus | null;
    completedTitle?: string;
    tabId?: number;
  }) => void;
  clearCastJob: () => Promise<void>;

  refreshAll: () => Promise<void>;
  refreshTabSnapshot: () => Promise<void>;
  clearSniffed: () => Promise<void>;
  pollStatus: () => Promise<void>;
  summonFloatingRemote: () => Promise<void>;

  scanDevices: () => Promise<void>;
  selectDevice: (target: string) => Promise<void>;
  addDevice: (target: string) => Promise<boolean>;
  removeDevice: (target: string) => Promise<void>;
  loadCapabilities: (refresh?: boolean) => Promise<void>;
  loadGatewayConfig: () => Promise<void>;
  saveGatewayConfig: (patch: {
    lan_ip?: string;
    torrserver_cache_mb?: number;
  }) => Promise<void>;

  castSniffedMedia: (item: SniffedMedia) => Promise<void>;
  inspectYouTubeQualities: (url: string, videoId: string) => Promise<void>;
  castYouTube: (
    url: string,
    title: string,
    quality: YouTubeQuality,
    sponsorblock: boolean
  ) => Promise<void>;
  inspectMagnet: (magnetUri: string, infoHash: string) => Promise<void>;
  castMagnet: (
    magnetUri: string,
    title: string,
    subtitleMode: SubtitleMode,
    fileIndex?: number
  ) => Promise<void>;
  castManualInput: (
    raw: string,
    title: string,
    options: {
      ytQuality: YouTubeQuality;
      sponsorblock: boolean;
      subtitleMode: SubtitleMode;
    }
  ) => Promise<void>;
  castTest: (mode: "mp4" | "mp4_ext_srt" | "mkv_softsub") => Promise<void>;
  resumeHistory: (item: HistoryItem) => Promise<void>;
  deleteHistory: (id: string) => Promise<void>;
}

export type StoreSet = (
  partial:
    | Partial<AppState>
    | ((state: AppState) => Partial<AppState>)
) => void;
export type StoreGet = () => AppState;
