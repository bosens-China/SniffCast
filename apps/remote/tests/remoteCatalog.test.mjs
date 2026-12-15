import test from "node:test";
import assert from "node:assert/strict";

import { GatewayClient } from "@sniffcast/shared/client";
import {
  appendUniqueCards,
  classifySmartInput,
  normalizeDirectInput,
} from "../src/modules/catalog/helpers.ts";

test("classifySmartInput distinguishes movie queries from direct links and magnets", () => {
  assert.equal(classifySmartInput(""), "empty");
  assert.equal(classifySmartInput("   "), "empty");

  assert.equal(classifySmartInput("https://www.4kvm.net/play/ch0nvstnc"), "url");
  assert.equal(classifySmartInput("http://example.com/movie.m3u8"), "url");
  assert.equal(classifySmartInput("magnet:?xt=urn:btih:5953ad5284d10d48edb2a3f0b2e665b082d16959"), "url");
  assert.equal(classifySmartInput("www.youtube.com/watch?v=dQw4w9WgXcQ"), "url");
  assert.equal(classifySmartInput("4kvm.net/play/ch0nvstnc"), "url");
  assert.equal(classifySmartInput("4kvm.net"), "url");

  assert.equal(classifySmartInput("流浪地球2"), "search");
  assert.equal(classifySmartInput("Interstellar 2014"), "search");
  assert.equal(classifySmartInput("肖申克的救赎"), "search");
  assert.equal(classifySmartInput("Mr.Bean"), "search");
  assert.equal(classifySmartInput("Dr.Stone"), "search");
  assert.equal(classifySmartInput("Dune.Part.Two"), "search");
});

test("normalizeDirectInput prepends https for bare domain URLs only", () => {
  assert.equal(normalizeDirectInput("https://example.com/a"), "https://example.com/a");
  assert.equal(normalizeDirectInput("magnet:?xt=urn:btih:abc"), "magnet:?xt=urn:btih:abc");
  assert.equal(normalizeDirectInput("www.4kvm.net/play/1"), "https://www.4kvm.net/play/1");
  assert.equal(normalizeDirectInput("流浪地球"), "流浪地球");
});

test("appendUniqueCards deduplicates paginated cards and preserves order", () => {
  const cardA = {
    id: "cilixiong:movie:1",
    source: "cilixiong",
    title: "肖申克的救赎",
    year: "1994",
    rating: "9.7",
    badge: "",
    poster_url: "",
    detail_url: "https://www.cilixiong.org/movie/1.html",
    media_kind: "movie",
  };
  const cardB = { ...cardA, id: "cilixiong:movie:2", title: "霸王别姬" };

  const merged = appendUniqueCards([cardA], [cardA, cardB]);
  assert.deepEqual(
    merged.map((c) => c.id),
    ["cilixiong:movie:1", "cilixiong:movie:2"]
  );
});

test("GatewayClient catalog endpoints and site URL config patch use expected URLs", async () => {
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
    const client = new GatewayClient("http://192.168.1.9:8000");

    await client.getCatalogFeed("douban_top250", 2, true);
    await client.searchCatalog("流浪地球");
    await client.resolveCatalogItem({
      title: "流浪地球2",
      source: "cilixiong",
      detail_url: "https://www.cilixiong.org/movie/2959.html",
      year: "2023",
      rating: "8.3",
    });
    await client.updateConfig({
      catalog_4kvm_url: "https://4kvm.example.com",
      catalog_cilixiong_url: "https://cili.example.com",
    });
    await client.getTorrServerStatus();
    await client.installTorrServer();

    assert.equal(calls.length, 6);
    assert.equal(
      calls[0].url,
      "http://192.168.1.9:8000/api/catalog/feed?feed=douban_top250&page=2&refresh=true"
    );
    assert.equal(
      calls[1].url,
      "http://192.168.1.9:8000/api/catalog/search?q=%E6%B5%81%E6%B5%AA%E5%9C%B0%E7%90%83"
    );
    assert.match(
      calls[2].url,
      /^http:\/\/192\.168\.1\.9:8000\/api\/catalog\/resolve\?title=.*source=cilixiong.*detail_url=/
    );
    assert.equal(calls[3].url, "http://192.168.1.9:8000/api/config");
    assert.deepEqual(JSON.parse(calls[3].init.body), {
      catalog_4kvm_url: "https://4kvm.example.com",
      catalog_cilixiong_url: "https://cili.example.com",
    });
    assert.equal(calls[4].url, "http://192.168.1.9:8000/api/magnet/torrserver/status");
    assert.equal(calls[5].url, "http://192.168.1.9:8000/api/magnet/torrserver/install");
    assert.equal(calls[5].init.method, "POST");
  } finally {
    globalThis.fetch = origFetch;
  }
});
