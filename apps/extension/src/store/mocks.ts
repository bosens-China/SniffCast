import type {
  DeviceCapabilities,
  DlnaDevice,
  HistoryItem,
  PlaybackStatus,
  TabSniffSnapshot,
} from "@sniffcast/shared";

export const MOCK_DEVICES: DlnaDevice[] = [
  {
    udn: "uuid:livingroom-4k-smart-tv",
    name: "客厅 4K 智能电视 (DLNA)",
    model_name: "4K Smart TV",
    manufacturer: "Smart TV",
    location: "http://192.168.31.118:49152/description.xml",
    ip: "192.168.31.118",
    has_av_transport: true,
    has_rendering_control: true,
    preferred: true,
  },
  {
    udn: "uuid:bedroom-tv-demo",
    name: "卧室投影仪 (DLNA)",
    model_name: "RS Pro 2",
    manufacturer: "XGIMI",
    location: "http://192.168.31.145:49152/description.xml",
    ip: "192.168.31.145",
    has_av_transport: true,
    has_rendering_control: true,
    preferred: false,
  },
];

export const MOCK_CAPABILITIES: DeviceCapabilities = {
  device: MOCK_DEVICES[0],
  summary: {
    mp4: true,
    mkv: true,
    hls_m3u8: true,
    mpeg_ts: true,
    webm: true,
    flv: true,
    hevc_h265: true,
    vp9: true,
    av1: false,
    subtitle_srt: true,
    subtitle_ass: false,
    subtitle_vtt: true,
  },
  sink_count: 14,
  sink: [
    "http-get:*:video/mp4:*",
    "http-get:*:video/x-matroska:*",
    "http-get:*:application/vnd.apple.mpegurl:*",
    "http-get:*:video/MP2T:*",
    "http-get:*:text/srt:*",
  ],
  source: [],
};

export const MOCK_TAB_SNAPSHOT: TabSniffSnapshot = {
  tabId: 1,
  pageUrl: "https://www.youtube.com/watch?v=LXb3EKWsInQ",
  pageTitle: "COSTA RICA IN 4K 60fps HDR (ULTRA HD) - YouTube",
  youtube: {
    videoId: "LXb3EKWsInQ",
    url: "https://www.youtube.com/watch?v=LXb3EKWsInQ",
    title: "COSTA RICA IN 4K 60fps HDR (ULTRA HD)",
    channel: "Jacob + Katie Schwarz",
    thumbnailUrl: "https://i.ytimg.com/vi/LXb3EKWsInQ/hqdefault.jpg",
    durationSec: 314,
    availableHeights: [2160, 1440, 1080, 720, 480, 360],
  },
  videoSummary: {
    hasVideoTag: true,
    hasBlobVideo: true,
    videoCount: 1,
    durationSec: 2540,
    resolution: "1920x1080",
    isDrmSuspected: false,
  },
  media: [
    {
      id: "mock-hls-1",
      url: "https://cdn.example-video.net/hls/ep08/master.m3u8?token=abc123",
      title: "三体 第08集 · 1080p 原画",
      format: "hls",
      sourceKind: "blob_resolved",
      mimeType: "application/vnd.apple.mpegurl",
      durationSec: 2742,
      resolution: "1920x1080",
      variants: [
        {
          url: "https://cdn.example-video.net/hls/ep08/1080p/index.m3u8?token=abc123",
          resolution: "1920x1080",
          height: 1080,
          bandwidth: 6_200_000,
        },
        {
          url: "https://cdn.example-video.net/hls/ep08/720p/index.m3u8?token=abc123",
          resolution: "1280x720",
          height: 720,
          bandwidth: 2_800_000,
        },
      ],
      hasAntiLeech: true,
      headers: {
        referer: "https://video.example.com/play/108",
        origin: "https://video.example.com",
      },
      isBlobBacked: true,
      blobHint: "已从页面 blob: MSE 播放器还原真实 m3u8 源流",
      pageUrl: "https://video.example.com/play/108",
      tabId: 1,
      detectedAt: Date.now() - 8000,
    },
    {
      id: "mock-mp4-2",
      url: "https://media.example.com/trailers/dune2-4k-hdr.mp4",
      title: "Dune Part Two 4K HDR 直链样本.mp4",
      format: "mp4",
      sourceKind: "direct",
      mimeType: "video/mp4",
      sizeBytes: 342_000_000,
      durationSec: 185,
      resolution: "3840x2160",
      hasAntiLeech: false,
      headers: {},
      isBlobBacked: false,
      pageUrl: "https://video.example.com/play/108",
      tabId: 1,
      detectedAt: Date.now() - 25000,
    },
  ],
  magnets: [
    {
      id: "mag_1234567890ABCDEF1234567890ABCDEF12345678",
      magnetUri:
        "magnet:?xt=urn:btih:1234567890ABCDEF1234567890ABCDEF12345678&dn=Interstellar.2014.2160p.UHD.BluRay.HDR.HEVC-SniffCast",
      infoHash: "1234567890ABCDEF1234567890ABCDEF12345678",
      displayName: "Interstellar.2014.2160p.UHD.BluRay.HDR.HEVC",
      sizeText: "18.6 GB",
      source: "page",
      files: [
        {
          index: 0,
          name: "Interstellar.2014.2160p.HDR.mkv",
          path: "Interstellar.2014/Interstellar.2014.2160p.HDR.mkv",
          sizeBytes: 19_971_597_926,
          durationSec: 10140,
          subtitles: [
            { id: "emb:0", name: "简中特效字幕 (内嵌)", lang: "zh", kind: "embedded" },
            { id: "ext:1", name: "Interstellar.chs.srt (外挂)", lang: "zh", kind: "external" },
          ],
        },
      ],
    },
    {
      id: "mag_ABCDEF1234567890ABCDEF1234567890ABCDEF12",
      magnetUri:
        "magnet:?xt=urn:btih:ABCDEF1234567890ABCDEF1234567890ABCDEF12&dn=Severance.S02.2160p.WEB-DL.Complete",
      infoHash: "ABCDEF1234567890ABCDEF1234567890ABCDEF12",
      displayName: "Severance.S02.2160p.WEB-DL 全10集合集",
      sizeText: "42.1 GB",
      source: "page",
      files: [
        {
          index: 0,
          name: "S02E01.2160p.HDR.mkv",
          path: "Severance.S02/S02E01.2160p.HDR.mkv",
          sizeBytes: 4_310_000_000,
        },
        {
          index: 1,
          name: "S02E02.2160p.HDR.mkv",
          path: "Severance.S02/S02E02.2160p.HDR.mkv",
          sizeBytes: 4_520_000_000,
        },
        {
          index: 2,
          name: "S02E03.2160p.HDR.mkv",
          path: "Severance.S02/S02E03.2160p.HDR.mkv",
          sizeBytes: 4_180_000_000,
        },
      ],
    },
  ],
};

export const MOCK_STATUS: PlaybackStatus = {
  connected: true,
  device: MOCK_DEVICES[0],
  transport_state: "PLAYING",
  position: 1425,
  duration: 10140,
  volume: 34,
  muted: false,
  media: {
    url: "http://192.168.31.240:8090/stream/Interstellar.mkv",
    title: "Interstellar.2014.2160p.HDR.mkv",
    source_type: "magnet",
    mime_type: "video/x-matroska",
  },
  magnet_stats: {
    downloadSpeedBytes: 14_800_000,
    peers: 42,
    preloadPercent: 100,
    activeFileIndex: 0,
  },
  lan_ip: "192.168.31.240",
  base_url: "http://192.168.31.240:8000",
  error: null,
};

export const MOCK_HISTORY: HistoryItem[] = [
  {
    id: "hist-1",
    url: "http://192.168.31.240:8090/stream/Interstellar.mkv",
    title: "Interstellar.2014.2160p.HDR.mkv",
    source_type: "magnet",
    position: 1425,
    duration: 10140,
    updated_at: Math.floor(Date.now() / 1000) - 600,
  },
  {
    id: "hist-2",
    url: "https://www.youtube.com/watch?v=LXb3EKWsInQ",
    title: "COSTA RICA IN 4K 60fps HDR (ULTRA HD)",
    source_type: "youtube",
    position: 112,
    duration: 314,
    updated_at: Math.floor(Date.now() / 1000) - 7200,
  },
];
