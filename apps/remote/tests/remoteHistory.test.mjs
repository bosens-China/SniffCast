import test from "node:test";
import assert from "node:assert/strict";

import { GatewayClient } from "@sniffcast/shared/client";
import {
  computeHistoryProgressPct,
  formatHistorySourceLabel,
  resolveHistoryPosterSrc,
} from "../src/modules/components/historyHelpers.ts";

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
