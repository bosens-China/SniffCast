import test from "node:test";
import assert from "node:assert/strict";

import { GatewayClient } from "@sniffcast/shared/client";
import {
  buildHistoryOnlineCard,
  computeHistoryProgressPct,
  extractHistoryCatalogContext,
  formatHistoryProgressText,
  formatHistorySourceLabel,
  isPortraitHistoryItem,
  resolveHistoryPosterSrc,
  resolveHistoryResumePlan,
} from "../src/modules/components/historyHelpers.ts";

test("local history uses the original library entry or temporary upload, never the previous playback URL", () => {
  for (const [source_type, source] of [
    ["library", { library_id: "root/电影/影片.mkv" }],
    ["upload", { upload_id: "temporary.mp4" }],
  ]) {
    const item = { source_type, url: "http://old/media/local/expired", extra: source };
    assert.deepEqual(resolveHistoryResumePlan(item), { kind: "local", source });
  }
  assert.equal(formatHistorySourceLabel("library"), "电脑媒体库");
  assert.equal(formatHistorySourceLabel("upload"), "临时上传");
});

test("resolveHistoryPosterSrc proxies external http(s) covers and rejects unsafe schemes", () => {
  assert.equal(resolveHistoryPosterSrc(null), null);
  assert.equal(resolveHistoryPosterSrc(""), null);
  assert.equal(resolveHistoryPosterSrc("data:image/png;base64,abc"), null);
  assert.equal(resolveHistoryPosterSrc("javascript:alert(1)"), null);

  const alreadyProxied =
    "/api/catalog/poster?url=https%3A%2F%2Fimg.example.com%2Fposter.jpg";
  assert.equal(resolveHistoryPosterSrc(alreadyProxied), alreadyProxied);

  assert.equal(
    resolveHistoryPosterSrc("https://i.ytimg.com/vi/abc123/hqdefault.jpg"),
    "/api/catalog/poster?url=https%3A%2F%2Fi.ytimg.com%2Fvi%2Fabc123%2Fhqdefault.jpg"
  );
});

test("formatHistorySourceLabel maps gateway source types to concise labels", () => {
  assert.equal(formatHistorySourceLabel("youtube"), "YouTube");
  assert.equal(formatHistorySourceLabel("magnet"), "磁力");
  assert.equal(formatHistorySourceLabel("proxy"), "网页流");
  assert.equal(formatHistorySourceLabel("sniff_blob"), "网页视频");
  assert.equal(formatHistorySourceLabel("direct"), "直链");
  assert.equal(formatHistorySourceLabel(""), "直链");
});

test("computeHistoryProgressPct clamps valid durations and handles missing values", () => {
  assert.equal(computeHistoryProgressPct(0, 100), 0);
  assert.equal(computeHistoryProgressPct(50, 0), 0);
  assert.equal(computeHistoryProgressPct(1, 1000), 2);
  assert.equal(computeHistoryProgressPct(45, 90), 50);
  assert.equal(computeHistoryProgressPct(120, 90), 100);
});

test("GatewayClient forwards poster_url on castDirect and castSniffMedia", async () => {
  const bodies = [];
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (_url, init) => {
    bodies.push(JSON.parse(String(init?.body || "{}")));
    return new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };

  try {
    const client = new GatewayClient("http://192.168.1.9:8000");
    await client.castDirect({
      url: "https://cdn.example.com/movie.mp4",
      title: "示例影片",
      poster_url: "https://img.example.com/cover.jpg",
    });
    await client.castSniffMedia({
      job_id: "job_1",
      media_id: "m_1",
      title: "网页影片",
      poster_url: "https://img.example.com/og.jpg",
    });

    assert.equal(bodies[0].poster_url, "https://img.example.com/cover.jpg");
    assert.equal(bodies[1].poster_url, "https://img.example.com/og.jpg");
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("resolveHistoryResumePlan chooses resilient resume strategy per source type", () => {
  const ytItem = {
    id: "h1",
    url: "http://127.0.0.1:8000/api/youtube/hls/old/index.m3u8",
    title: "YouTube 4K",
    source_type: "youtube",
    position: 45,
    duration: 600,
    extra: { video_id: "dQw4w9WgXcQ" },
    updated_at: 1,
  };
  assert.deepEqual(resolveHistoryResumePlan(ytItem), {
    kind: "youtube",
    url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    title: "YouTube 4K",
    posterUrl: undefined,
  });

  const magnetItem = {
    id: "h2",
    url: "http://127.0.0.1:8090/stream/movie.mkv",
    title: "4K Remux",
    source_type: "magnet",
    position: 100,
    duration: 7200,
    extra: { info_hash: "abcdef123456", file_index: 2, subtitle_mode: "auto" },
    updated_at: 2,
  };
  assert.deepEqual(resolveHistoryResumePlan(magnetItem), {
    kind: "magnet",
    magnetUri: "magnet:?xt=urn:btih:abcdef123456",
    fileIndex: 2,
    subtitleMode: "auto",
    title: "4K Remux",
    posterUrl: undefined,
  });

  const seriesItem = {
    id: "h3",
    url: "http://127.0.0.1:8000/proxy/expired/index.m3u8",
    title: "庆余年 · 第2集",
    source_type: "proxy",
    position: 120,
    duration: 2700,
    catalog_context: {
      source: "4kvm",
      detail_url: "https://www.4kvm.org/seasons/qyn",
      title: "庆余年",
      series_key: "series_qyn",
      media_kind: "tv",
      episode_label: "第2集",
      episode_url: "https://www.4kvm.org/artplayer?id=2",
    },
    updated_at: 3,
  };
  const plan = resolveHistoryResumePlan(seriesItem);
  assert.equal(plan.kind, "online");
  assert.equal(plan.url, "https://www.4kvm.org/artplayer?id=2");
  assert.equal(extractHistoryCatalogContext(seriesItem)?.detail_url, "https://www.4kvm.org/seasons/qyn");
  assert.match(formatHistoryProgressText(seriesItem), /第2集/);
  assert.equal(
    buildHistoryOnlineCard({
      url: plan.url,
      title: plan.title,
      catalogContext: plan.catalogContext,
    }).detail_url,
    "https://www.4kvm.org/artplayer?id=2"
  );
});

test("GatewayClient.clearHistory sends DELETE /api/history", async () => {
  const calls = [];
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), method: init?.method });
    return new Response(JSON.stringify({ ok: true, items: [] }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };
  try {
    const client = new GatewayClient("http://192.168.1.9:8000");
    const res = await client.clearHistory();
    assert.equal(res.ok, true);
    assert.deepEqual(calls, [{ url: "http://192.168.1.9:8000/api/history", method: "DELETE" }]);
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("isPortraitHistoryItem distinguishes catalog posters from YouTube landscape thumbnails", () => {
  assert.equal(
    isPortraitHistoryItem({
      id: "yt1", url: "https://youtu.be/abc", title: "YT", source_type: "youtube",
      position: 0, duration: 100, poster_url: "https://i.ytimg.com/vi/abc/hqdefault.jpg", updated_at: 1,
    }),
    false
  );
  assert.equal(
    isPortraitHistoryItem({
      id: "cat1", url: "http://127.0.0.1:8000/proxy/1", title: "庆余年", source_type: "proxy",
      position: 0, duration: 2700,
      catalog_context: { source: "4kvm", detail_url: "https://www.4kvm.org/seasons/qyn", title: "庆余年" },
      updated_at: 2,
    }),
    true
  );
  assert.equal(
    isPortraitHistoryItem({
      id: "db1", url: "http://127.0.0.1:8000/proxy/2", title: "两京十五日", source_type: "proxy",
      position: 0, duration: 2700,
      poster_url: "/api/catalog/poster?url=https%3A%2F%2Fimg1.doubanio.com%2Fp.jpg",
      updated_at: 3,
    }),
    true
  );
});
