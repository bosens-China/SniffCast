import test from "node:test";
import assert from "node:assert/strict";

import { GatewayClient } from "@sniffcast/shared/client";
import {
  classifySmartInput,
  normalizeDirectInput,
} from "../src/modules/catalog/helpers.ts";
import {
  buildRemoteUrl,
  catalogContextToDetailRoute,
  createHomeRoute,
  createSearchRoute,
  detailCardToRoute,
  getBackLabelForRoute,
  getRouteSection,
  parseRemoteRoute,
  routeToDetailCard,
  youtubeItemToDetailRoute,
} from "../src/modules/routing/routes.ts";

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
    await client.searchCatalogYouTube("庆余年", 18, 18);
    await client.setCatalogPlaybackContext({
      media_url: "http://192.168.1.9:8000/proxy/p1/index.m3u8",
      source: "4kvm",
      detail_url: "https://www.4kvm.net/play/qyn",
      title: "庆余年",
    });
    await client.listSearchHistory();
    await client.deleteSearchHistory("庆余年");
    await client.deleteSearchHistory();
    await client.checkCatalogConnectivity();

    assert.equal(calls.length, 12);
    assert.equal(calls[11].url, "http://192.168.1.9:8000/api/catalog/connectivity");
    assert.equal(
      calls[6].url,
      "http://192.168.1.9:8000/api/catalog/search/youtube?q=%E5%BA%86%E4%BD%99%E5%B9%B4&offset=18&limit=18"
    );
    assert.equal(calls[7].url, "http://192.168.1.9:8000/api/catalog/playback-context");
    assert.equal(calls[7].init.method, "POST");
    assert.equal(calls[8].url, "http://192.168.1.9:8000/api/catalog/search-history");
    assert.equal(
      calls[9].url,
      "http://192.168.1.9:8000/api/catalog/search-history?q=%E5%BA%86%E4%BD%99%E5%B9%B4"
    );
    assert.equal(calls[9].init.method, "DELETE");
    assert.equal(calls[10].url, "http://192.168.1.9:8000/api/catalog/search-history");
    assert.equal(calls[10].init.method, "DELETE");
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

test("remote URL router round-trips home, search, detail, sniff, and history routes", () => {
  assert.equal(buildRemoteUrl(createHomeRoute("douban_top250", 1)), "/");
  assert.equal(buildRemoteUrl(createHomeRoute("hot", 1)), "/?feed=hot");
  assert.equal(buildRemoteUrl(createHomeRoute("imdb_top250", 2)), "/?feed=imdb_top250&page=2");
  assert.equal(buildRemoteUrl(createHomeRoute("monthly_hot", 1)), "/?feed=monthly_hot");
  assert.equal(buildRemoteUrl(createHomeRoute("latest_movies", 1)), "/?feed=latest_movies");
  assert.equal(buildRemoteUrl(createHomeRoute("latest_tv", 1)), "/?feed=latest_tv");
  assert.equal(buildRemoteUrl(createHomeRoute("douban_top250", 3)), "/?page=3");
  assert.deepEqual(parseRemoteRoute("/", "?feed=hot&page=2"), {
    name: "home",
    feed: "hot",
    page: 2,
  });
  assert.deepEqual(parseRemoteRoute("/", "?feed=latest_tv&page=1"), {
    name: "home",
    feed: "latest_tv",
    page: 1,
  });

  const searchRoute = createSearchRoute("庆余年", "youtube");
  const searchUrl = buildRemoteUrl(searchRoute);
  assert.equal(searchUrl, "/search?q=%E5%BA%86%E4%BD%99%E5%B9%B4&tab=youtube");
  const [searchPath, searchQs] = searchUrl.split("?");
  assert.deepEqual(parseRemoteRoute(searchPath, `?${searchQs}`), searchRoute);
  assert.equal(getRouteSection(searchRoute), "discover");

  const card = {
    id: "4kvm:ep1",
    source: "4kvm",
    title: "庆余年 第二季",
    year: "2024",
    rating: "8.0",
    badge: "全36集",
    poster_url: "/api/catalog/poster?url=https%3A%2F%2Fimg.example.com%2Fp.jpg",
    detail_url: "https://www.4kvm.net/play/qyn2",
    media_kind: "drama",
  };
  const detailRoute = detailCardToRoute(card, "source_only");
  const detailUrl = buildRemoteUrl(detailRoute);
  assert.ok(detailUrl.includes("mode=source_only"));
  const [detailPath, detailQs] = detailUrl.split("?");
  const parsedDetail = parseRemoteRoute(detailPath, `?${detailQs}`);
  assert.deepEqual(parsedDetail, detailRoute);
  assert.equal(routeToDetailCard(parsedDetail).title, "庆余年 第二季");
  assert.equal(detailCardToRoute(card, "aggregate").mode, "aggregate");
  assert.ok(!buildRemoteUrl(detailCardToRoute(card, "aggregate")).includes("mode="));

  assert.equal(getRouteSection(parseRemoteRoute("/sniff", "")), "sniff");
  assert.equal(getRouteSection(parseRemoteRoute("/history", "")), "history");
  assert.equal(getBackLabelForRoute(searchRoute), "返回搜索结果");
  assert.equal(getBackLabelForRoute(createHomeRoute("hot", 1)), "返回热播榜");
  assert.equal(getBackLabelForRoute(null), "返回首页");

  const resumedRoute = catalogContextToDetailRoute({
    source: "4kvm",
    detail_url: "https://www.4kvm.net/play/qyn2",
    title: "庆余年 第二季",
    year: "2024",
    rating: "8.0",
    poster_url: "",
    media_kind: "drama",
    badge: "全36集",
    series_key: "4kvm:https://www.4kvm.net/play/qyn2",
    episode_url: "https://www.4kvm.net/play/e2",
    episode_label: "第 2 集",
    episode_index: 1,
    total_episodes: 36,
  });
  assert.equal(resumedRoute.name, "detail");
  assert.equal(resumedRoute.title, "庆余年 第二季");
  assert.equal(resumedRoute.mediaKind, "drama");

  const ytRoute = youtubeItemToDetailRoute({
    id: "yt1",
    title: "Test YouTube Video",
    channel: "Test Channel",
    duration_sec: 125,
    view_count: 1000,
    thumbnail_url: "https://i.ytimg.com/vi/abc12345678/hqdefault.jpg",
    url: "https://www.youtube.com/watch?v=abc12345678",
    is_playlist: false,
    playlist_count: 0,
  });
  const ytUrl = buildRemoteUrl(ytRoute);
  assert.ok(ytUrl.startsWith("/detail?source=youtube&"));
  const [ytPath, ytQs] = ytUrl.split("?");
  assert.deepEqual(parseRemoteRoute(ytPath, `?${ytQs}`), ytRoute);
  assert.equal(getRouteSection(ytRoute), "discover");
  assert.equal(getBackLabelForRoute(ytRoute), "返回「Test YouTube Video」");
});
