import test from "node:test";
import assert from "node:assert/strict";

import { GatewayClient } from "@sniffcast/shared/client";
import { DIRECT_UPLOAD_LIMIT, uploadAndCastLocal } from "@sniffcast/shared/local";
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

function installMockUploadEnv(handler) {
  const origXhr = globalThis.XMLHttpRequest;
  const origFetch = globalThis.fetch;
  const cancels = [];

  globalThis.fetch = async (url, init) => {
    cancels.push({ url: String(url), method: init?.method, headers: init?.headers });
    return new Response(JSON.stringify({ ok: true }), { status: 200 });
  };

  class MockXMLHttpRequest {
    constructor() {
      this.headers = {};
      this.upload = {};
      this.status = 0;
      this.response = null;
      this.aborted = false;
    }
    open(method, url) {
      this.method = method;
      this.url = url;
    }
    setRequestHeader(name, value) {
      this.headers[name] = value;
    }
    abort() {
      this.aborted = true;
      this.onabort?.();
      this.onloadend?.();
    }
    send(body) {
      queueMicrotask(async () => {
        if (this.aborted) return;
        try {
          const res = await handler({
            method: this.method,
            url: this.url,
            headers: this.headers,
            body,
            xhr: this,
          });
          if (this.aborted) return;
          if (res?.progress != null) this.upload.onprogress?.({ loaded: res.progress });
          this.status = res?.status ?? 200;
          this.response = res?.response ?? {};
          this.onload?.();
          this.onloadend?.();
        } catch {
          if (!this.aborted) {
            this.onerror?.();
            this.onloadend?.();
          }
        }
      });
    }
  }

  globalThis.XMLHttpRequest = MockXMLHttpRequest;
  return {
    cancels,
    restore() {
      globalThis.XMLHttpRequest = origXhr;
      globalThis.fetch = origFetch;
    },
  };
}

test("uploadAndCastLocal handles small direct upload and large progressive upload with tail_ready", async () => {
  const requests = [];
  const env = installMockUploadEnv(async ({ url, headers }) => {
    requests.push({ url, headers });
    if (url.endsWith("/api/local/upload")) {
      return { progress: 12, response: { upload_id: "u_small" } };
    }
    if (url.endsWith("/api/local/start")) {
      return { response: { upload_id: "u_big", writer: "w_secret", block: 1024, next: 0 } };
    }
    if (url.endsWith("/api/local/part/u_big/0")) {
      return { progress: 1024, response: { playable: true, next: -1 } };
    }
    if (url.endsWith("/api/local/next/u_big")) {
      const nextCalls = requests.filter((r) => r.url.endsWith("/api/local/next/u_big")).length;
      if (nextCalls === 1) return { response: { playable: true, next: -1, tail_ready: true } };
      return { response: { playable: true, next: 1, tail_ready: true } };
    }
    if (url.endsWith("/api/local/goal/u_big/all")) {
      return { response: { ok: true } };
    }
    if (url.endsWith("/api/local/part/u_big/1")) {
      return { progress: 1024, response: { playable: true, next: null } };
    }
    return { status: 404, response: { detail: "unexpected" } };
  });

  try {
    const smallFile = new Blob(["hello world!"]);
    smallFile.name = "clip.mp4";
    const smallCasts = [];
    const smallRes = await uploadAndCastLocal(
      "http://gw",
      smallFile,
      new AbortController(),
      () => {},
      async (src) => { smallCasts.push(src); },
      () => {},
      () => {}
    );
    assert.equal(smallRes, "complete");
    assert.deepEqual(smallCasts, [{ upload_id: "u_small" }]);
    assert.equal(requests[0].headers["X-Media-Name"], "clip.mp4");

    // Large progressive file (fake size > DIRECT_UPLOAD_LIMIT with lightweight slice)
    const bigFile = {
      name: "movie.mkv",
      size: DIRECT_UPLOAD_LIMIT + 2048,
      slice: () => new Blob([new Uint8Array(1024)]),
    };
    const bigCasts = [];
    const tailStates = [];
    let chooseGoal = null;
    const bigRes = await uploadAndCastLocal(
      "http://gw",
      bigFile,
      new AbortController(),
      () => {},
      async (src) => { bigCasts.push(src); },
      (choose) => { chooseGoal = choose; },
      (ready) => { tailStates.push(ready); }
    );
    assert.equal(bigRes, "complete");
    assert.deepEqual(bigCasts, [{ upload_id: "u_big" }]);
    assert.deepEqual(tailStates, [true]);
    assert.equal(typeof chooseGoal, "function");
    await chooseGoal("all");
    assert.equal(env.cancels.length, 0);
  } finally {
    env.restore();
  }
});

test("uploadAndCastLocal handles stopped status and cancel-on-abort vs remaining-after-tail-ready", async () => {
  let mode = "stopped";
  const env = installMockUploadEnv(async ({ url }) => {
    if (url.endsWith("/api/local/start")) {
      return { response: { upload_id: `u_${mode}`, writer: "w_key", block: 512, next: -1 } };
    }
    if (url.endsWith(`/api/local/next/u_stopped`)) {
      return { response: { playable: true, next: -1, stopped: true } };
    }
    if (url.endsWith(`/api/local/next/u_tail`)) {
      return { response: { playable: true, next: -1, tail_ready: true } };
    }
    return { status: 500, response: { detail: "boom" } };
  });

  try {
    const fakeBig = {
      name: "big.mp4",
      size: DIRECT_UPLOAD_LIMIT + 1024,
      slice: () => new Blob([new Uint8Array(512)]),
    };

    const stoppedRes = await uploadAndCastLocal(
      "http://gw",
      fakeBig,
      new AbortController(),
      () => {},
      async () => {},
      () => {},
      () => {}
    );
    assert.equal(stoppedRes, "stopped");
    assert.equal(env.cancels.length, 1);
    assert.equal(env.cancels[0].url, "http://gw/api/local/cancel/u_stopped");

    // Abort after tail_ready resolves cleanly as "remaining" without cancelling upload
    mode = "tail";
    const ctrl = new AbortController();
    const tailRes = await uploadAndCastLocal(
      "http://gw",
      fakeBig,
      ctrl,
      () => {},
      async () => {},
      () => {},
      (ready) => {
        if (ready) ctrl.abort("detach");
      }
    );
    assert.equal(tailRes, "remaining");
    assert.equal(env.cancels.length, 1);
  } finally {
    env.restore();
  }
});
