import test from "node:test";
import assert from "node:assert/strict";

import { GatewayClient, GatewayError } from "@sniffcast/shared/client";
import {
  MASTER_VARIANT_VALUE,
  WS_RECONNECT_BACKOFF_MS,
  buildSniffSubscribeFrame,
  buildYouTubeQualityOptions,
  formatMediaBadgeLabel,
  formatVariantLabel,
  getSniffInputKindLabel,
  getSwitchableYouTubeHeights,
  getWsReconnectDelayMs,
  hasActivePlayback,
  hasSeparateAudioRendition,
  isSniffJobActive,
  isSniffJobNotFoundError,
  resolvePlaybackBadgeInfo,
  resolveSelectedVariantValue,
  resolveVariantUrlForCast,
  sendSniffSubscribe,
  shouldAcceptSniffJobUpdate,
  shouldScheduleWsReconnect,
} from "../src/modules/sniff/helpers.ts";

test("GatewayClient sniff and auth endpoints use expected paths, methods, and bodies", async () => {
  const calls = [];
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), init });
    return new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };

  try {
    const client = new GatewayClient("http://192.168.1.5:8000/");

    await client.createSniffJob({ url: "https://example.com/watch", force_browser: true });
    await client.getSniffJob("job/123");
    await client.cancelSniffJob("job/123");
    await client.castSniffMedia({
      job_id: "job/123",
      media_id: "m1",
      variant_url: "https://cdn.example.com/1080p.m3u8",
      title: "Sample",
    });
    await client.getBrowserAuthStatus();
    await client.openBrowserAuth("https://member.example.com/login");
    await client.openBrowserAuth();
    await client.completeBrowserAuth();
    await client.clearBrowserAuth();

    assert.equal(calls.length, 9);

    assert.equal(calls[0].url, "http://192.168.1.5:8000/api/sniff/jobs");
    assert.equal(calls[0].init.method, "POST");
    assert.deepEqual(JSON.parse(calls[0].init.body), {
      url: "https://example.com/watch",
      force_browser: true,
    });

    assert.equal(calls[1].url, "http://192.168.1.5:8000/api/sniff/jobs/job%2F123");
    assert.equal(calls[1].init.method, undefined);

    assert.equal(calls[2].url, "http://192.168.1.5:8000/api/sniff/jobs/job%2F123/cancel");
    assert.equal(calls[2].init.method, "POST");

    assert.equal(calls[3].url, "http://192.168.1.5:8000/api/sniff/cast");
    assert.equal(calls[3].init.method, "POST");
    assert.deepEqual(JSON.parse(calls[3].init.body), {
      job_id: "job/123",
      media_id: "m1",
      variant_url: "https://cdn.example.com/1080p.m3u8",
      title: "Sample",
    });

    assert.equal(calls[4].url, "http://192.168.1.5:8000/api/sniff/auth/status");
    assert.equal(calls[4].init.method, undefined);

    assert.equal(calls[5].url, "http://192.168.1.5:8000/api/sniff/auth/open");
    assert.equal(calls[5].init.method, "POST");
    assert.deepEqual(JSON.parse(calls[5].init.body), {
      url: "https://member.example.com/login",
    });

    assert.equal(calls[6].url, "http://192.168.1.5:8000/api/sniff/auth/open");
    assert.equal(calls[6].init.method, "POST");
    assert.deepEqual(JSON.parse(calls[6].init.body), {});

    assert.equal(calls[7].url, "http://192.168.1.5:8000/api/sniff/auth/complete");
    assert.equal(calls[7].init.method, "POST");

    assert.equal(calls[8].url, "http://192.168.1.5:8000/api/sniff/auth/clear");
    assert.equal(calls[8].init.method, "POST");
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("buildYouTubeQualityOptions maps available heights and falls back cleanly", () => {
  const full = buildYouTubeQualityOptions([720, 2160, 1080, 1440]);
  assert.deepEqual(
    full.map((o) => o.value),
    ["4k", "1440p", "1080p", "720p"]
  );
  assert.match(full[0].label, /4K.*最高/);

  const lowOnly = buildYouTubeQualityOptions([480, 360]);
  assert.deepEqual(lowOnly, [{ value: "best", label: "480p (最高)" }]);

  const fallback = buildYouTubeQualityOptions([]);
  assert.equal(fallback[0].value, "best");
  assert.equal(fallback.length, 5);
});

test("HLS variant selection defaults to master when separate audio rendition exists", () => {
  const demuxedManifest = [
    "#EXTM3U",
    '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aac",NAME="Main",URI="audio.m3u8"',
    "#EXT-X-STREAM-INF:BANDWIDTH=4500000,RESOLUTION=1920x1080",
    "1080p.m3u8",
  ].join("\n");

  const baseItem = {
    id: "m_hls",
    url: "https://cdn.example.com/master.m3u8",
    title: "Movie",
    format: "hls",
    sourceKind: "blob_resolved",
    hasAntiLeech: true,
    headers: {},
    isBlobBacked: true,
    pageUrl: "https://video.example.com/1",
    tabId: 0,
    detectedAt: 1,
    variants: [
      { url: "https://cdn.example.com/1080p.m3u8", resolution: "1920x1080", height: 1080 },
      { url: "https://cdn.example.com/720p.m3u8", resolution: "1280x720", height: 720 },
    ],
  };

  assert.equal(hasSeparateAudioRendition(demuxedManifest), true);
  assert.equal(hasSeparateAudioRendition("#EXTM3U\n#EXTINF:6.0,\nseg1.ts"), false);

  const demuxedItem = { ...baseItem, manifestText: demuxedManifest };
  assert.equal(resolveSelectedVariantValue(demuxedItem), MASTER_VARIANT_VALUE);
  assert.equal(resolveVariantUrlForCast(demuxedItem, MASTER_VARIANT_VALUE), undefined);

  assert.equal(
    resolveSelectedVariantValue(baseItem),
    "https://cdn.example.com/1080p.m3u8"
  );
  assert.equal(
    resolveVariantUrlForCast(baseItem, "https://cdn.example.com/720p.m3u8"),
    "https://cdn.example.com/720p.m3u8"
  );
  assert.equal(
    resolveSelectedVariantValue(demuxedItem, "https://cdn.example.com/720p.m3u8"),
    "https://cdn.example.com/720p.m3u8"
  );
});

test("remote formatting, stream health switcher, and job state helpers", () => {
  assert.equal(
    formatVariantLabel({ url: "u", resolution: "3840x2160", height: 2160 }, 0),
    "4K · 3840x2160"
  );
  assert.equal(
    formatVariantLabel({ url: "u", bandwidth: 3_500_000 }, 1),
    "3.5 Mbps"
  );
  assert.equal(formatMediaBadgeLabel("hls"), "HLS · m3u8");
  assert.equal(formatMediaBadgeLabel("mp4"), "MP4");
  assert.equal(getSniffInputKindLabel("webpage"), "网页嗅探");
  assert.equal(isSniffJobActive("queued"), true);
  assert.equal(isSniffJobActive("running"), true);
  assert.equal(isSniffJobActive("completed"), false);

  const heights = getSwitchableYouTubeHeights({
    status: "healthy",
    height: 1080,
    available_heights: [480, 720, 1080, 2160],
    buffer_pct: 50,
    speed_bps: 1000,
    target_bps: 500,
    reconnects: 0,
    route: "direct",
  });
  assert.deepEqual(heights, [2160, 1080, 720]);

  assert.equal(resolvePlaybackBadgeInfo("PLAYING", true).label, "正在播放");
  assert.equal(resolvePlaybackBadgeInfo("PAUSED_PLAYBACK", true).label, "已暂停");
  assert.equal(resolvePlaybackBadgeInfo("TRANSITIONING", true).label, "缓冲中");
  assert.equal(resolvePlaybackBadgeInfo(undefined, true).label, "空闲");

  assert.equal(
    hasActivePlayback({
      connected: true,
      device: null,
      transport_state: "PLAYING",
      position: 10,
      duration: 120,
      volume: 50,
      muted: false,
      media: { url: "http://lan/video.mp4", title: "Test", source_type: "direct" },
      lan_ip: "192.168.1.2",
      base_url: "http://192.168.1.2:8000",
      error: null,
    }),
    true
  );
  assert.equal(hasActivePlayback(null), false);
});

test("WS sniff subscription frame and cross-device hijack guard", () => {
  assert.equal(
    buildSniffSubscribeFrame("job_42"),
    '{"type":"subscribe_sniff","job_id":"job_42"}'
  );

  const sent = [];
  const openWs = { readyState: 1, send: (data) => sent.push(data) };
  const connectingWs = { readyState: 0, send: (data) => sent.push(data) };
  const failingWs = {
    readyState: 1,
    send: () => {
      throw new Error("socket closed");
    },
  };

  assert.equal(sendSniffSubscribe(openWs, "job_42"), true);
  assert.deepEqual(sent, ['{"type":"subscribe_sniff","job_id":"job_42"}']);
  assert.equal(sendSniffSubscribe(connectingWs, "job_42"), false);
  assert.equal(sendSniffSubscribe(openWs, null), false);
  assert.equal(sendSniffSubscribe(null, "job_42"), false);
  assert.equal(sendSniffSubscribe(failingWs, "job_42"), false);

  // Idle tab (activeJobId=null) must reject incoming sniff_job frames
  assert.equal(shouldAcceptSniffJobUpdate(null, "other_job"), false);
  assert.equal(shouldAcceptSniffJobUpdate("job_a", "job_b"), false);
  assert.equal(shouldAcceptSniffJobUpdate("job_a", "job_a"), true);
});

test("GatewayClient 404 errors are surfaced as GatewayError(404) for job reset", async () => {
  const origFetch = globalThis.fetch;
  globalThis.fetch = async () =>
    new Response(JSON.stringify({ detail: "Sniff job not found" }), {
      status: 404,
      headers: { "Content-Type": "application/json" },
    });

  try {
    const client = new GatewayClient("http://192.168.1.5:8000");

    await assert.rejects(
      () => client.getSniffJob("missing_job"),
      (err) => {
        assert.ok(err instanceof GatewayError);
        assert.equal(err.status, 404);
        assert.equal(isSniffJobNotFoundError(err), true);
        return true;
      }
    );

    await assert.rejects(
      () => client.cancelSniffJob("missing_job"),
      (err) => {
        assert.ok(err instanceof GatewayError);
        assert.equal(err.status, 404);
        return true;
      }
    );

    assert.equal(isSniffJobNotFoundError(new GatewayError("boom", 500)), false);
    assert.equal(isSniffJobNotFoundError(new Error("network")), false);
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("WS reconnect backoff caps at 30s and skips hidden tabs", () => {
  assert.deepEqual([...WS_RECONNECT_BACKOFF_MS], [2000, 4000, 8000, 15000, 30000]);
  assert.equal(getWsReconnectDelayMs(-1), 2000);
  assert.equal(getWsReconnectDelayMs(Number.NaN), 2000);
  assert.equal(getWsReconnectDelayMs(0), 2000);
  assert.equal(getWsReconnectDelayMs(1), 4000);
  assert.equal(getWsReconnectDelayMs(2), 8000);
  assert.equal(getWsReconnectDelayMs(3), 15000);
  assert.equal(getWsReconnectDelayMs(4), 30000);
  assert.equal(getWsReconnectDelayMs(99), 30000);

  assert.equal(shouldScheduleWsReconnect("visible"), true);
  assert.equal(shouldScheduleWsReconnect(undefined), true);
  assert.equal(shouldScheduleWsReconnect("hidden"), false);
});

test("GatewayClient.castJob dispatches local casts to /api/cast/local", async () => {
  const calls = [];
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), body: JSON.parse(String(init?.body || "{}")) });
    return new Response(JSON.stringify({ connected: true }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };
  try {
    const client = new GatewayClient("http://127.0.0.1:8000");
    await client.castJob(
      "local",
      { library_id: "root/movie.mkv", start_position: 42 },
      "http://192.168.1.9:1400/desc.xml"
    );
    assert.deepEqual(calls, [
      {
        url: "http://127.0.0.1:8000/api/cast/local",
        body: {
          library_id: "root/movie.mkv",
          start_position: 42,
          device_target: "http://192.168.1.9:1400/desc.xml",
        },
      },
    ]);
  } finally {
    globalThis.fetch = origFetch;
  }
});
