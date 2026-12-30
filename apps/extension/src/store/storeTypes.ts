import type {
  ActiveCastJob,
  DeviceCapabilities,
  DlnaDevice,
  GatewayConfigResponse,
  HistoryItem,
  MagnetFileItem,
  PendingCastState,
  PlaybackStatus,
  SniffedMedia,
  SubtitleMode,
  TabCastSessionInfo,
  TabSniffSnapshot,
  TestCastMode,
  ThemeMode,
  YouTubeQuality,
} from "@sniffcast/shared";
import type { CastJobUpdate } from "@/lib/runtime/messaging";

export type { PendingCastState };
export type MainTab = "sniff" | "magnet";
export type AppSurface = "popup" | "sidepanel";

export interface ToastMessage {
  id: number;
  text: string;
  tone: "info" | "loading" | "success" | "error";
}

export interface AppState {
  initialized: boolean;
  surface: AppSurface;
  checkingGateway: boolean;
  gatewayUrl: string;
  gatewayOnline: boolean;
  gatewayError: string | null;
  theme: ThemeMode;
  activeTab: MainTab;
  settingsOpen: boolean;

  devices: DlnaDevice[];
  selectedDevice: DlnaDevice | null;
  tabDeviceSelections: Record<number, string>;
  scanning: boolean;
  pendingCast: PendingCastState | null;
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
  setActiveTab: (tab: MainTab) => void;
  setSettingsOpen: (open: boolean) => void;
  setTheme: (mode: ThemeMode) => Promise<void>;
  cycleTheme: () => Promise<void>;
  setGatewayUrl: (url: string) => Promise<void>;
  showToast: (
    text: string,
    tone?: "info" | "loading" | "success" | "error"
  ) => void;

  syncActiveCastJob: () => Promise<void>;
  syncTabCastSessions: () => Promise<void>;
  handleCastSessionsUpdated: (sessions: TabCastSessionInfo[]) => void;
  handleCastJobUpdated: (msg: CastJobUpdate) => void;
  clearCastJob: () => Promise<void>;

  refreshAll: () => Promise<void>;
  refreshTabSnapshot: () => Promise<void>;
  clearSniffed: () => Promise<void>;
  pollStatus: () => Promise<void>;
  summonFloatingRemote: () => Promise<void>;

  scanDevices: (options?: { silent?: boolean }) => Promise<void>;
  cancelPendingCast: () => void;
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
  castTest: (mode: TestCastMode) => Promise<void>;
  resumeHistory: (item: HistoryItem) => Promise<void>;
  deleteHistory: (id: string) => Promise<void>;
}

export type StoreSet = (
  partial:
    | Partial<AppState>
    | ((state: AppState) => Partial<AppState>)
) => void;
export type StoreGet = () => AppState;
