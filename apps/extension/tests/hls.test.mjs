import test from "node:test";
import assert from "node:assert/strict";

import {
  MIN_HLS_AD_DURATION_SEC,
  formatM3u8Hint,
  mergeSniffedMedia,
  parseM3u8Manifest,
  toMediaVariants,
} from "../src/lib/sniffer/index.ts";

test("parseM3u8Manifest & toMediaVariants: parses Master variants, resolves relative URLs, and deduplicates by height in descending order", () => {
  const masterWithDupes = [
    "#EXTM3U",
    "#EXT-X-VERSION:6",
    '#EXT-X-STREAM-INF:BANDWIDTH=1500000,RESOLUTION=854x480',
    "480p.m3u8",
    '#EXT-X-STREAM-INF:BANDWIDTH=4200000,RESOLUTION=1920x1080,CODECS="avc1.640028"',
    "1080p-low.m3u8",
    '#EXT-X-STREAM-INF:BANDWIDTH=8500000,RESOLUTION=1920x1080,CODECS="hvc1.1.6.L120"',
    "https://cdn2.example.com/1080p-high.m3u8",
    '#EXT-X-STREAM-INF:BANDWIDTH=3000000,RESOLUTION=1280x720',
    "./720p/stream.m3u8?auth=1",
    '#EXT-X-STREAM-INF:BANDWIDTH=2900000,RESOLUTION=1280x720',
    "./720p/stream.m3u8?auth=1",
    '#EXT-X-STREAM-INF:BANDWIDTH=16000000,AVERAGE-BANDWIDTH=15000000,RESOLUTION=3840x2160,CODECS="hvc1.1.6.L153.B0,mp4a.40.2",FRAME-RATE=60.000,NAME="4K"',
    "/uhd/2160p.m3u8",
  ].join("\n");

  const baseUrl = "https://video.example.com/hls/ep03/master.m3u8?sig=99";
  const info = parseM3u8Manifest(masterWithDupes, baseUrl);
  assert.equal(info.kind, "master");
  assert.equal(info.isMaster, true);
  assert.equal(info.isLikelyAd, false);
  assert.equal(info.variants.length, 4);
  assert.equal(info.bestVariant?.averageBandwidth, 15000000);
  assert.equal(info.bestVariant?.frameRate, 60);
  assert.equal(info.bestVariant?.name, "4K");
  assert.match(formatM3u8Hint(info) || "", /3840x2160/);

  const mediaVariants = toMediaVariants(info.variants);
  assert.deepEqual(mediaVariants, [
    {
      url: "https://video.example.com/uhd/2160p.m3u8",
      resolution: "3840x2160",
      height: 2160,
      bandwidth: 16000000,
    },
    {
      url: "https://cdn2.example.com/1080p-high.m3u8",
      resolution: "1920x1080",
      height: 1080,
      bandwidth: 8500000,
    },
    {
      url: "https://video.example.com/hls/ep03/720p/stream.m3u8?auth=1",
      resolution: "1280x720",
      height: 720,
      bandwidth: 3000000,
    },
    {
      url: "https://video.example.com/hls/ep03/480p.m3u8",
      resolution: "854x480",
      height: 480,
      bandwidth: 1500000,
    },
  ]);

  // Verify mergeSniffedMedia preserves variants
  const merged = mergeSniffedMedia(
    [
      {
        id: "v1",
        url: baseUrl,
        title: "EP03",
        format: "hls",
        sourceKind: "blob_resolved",
        variants: mediaVariants,
        hasAntiLeech: true,
        headers: { referer: "https://video.example.com/" },
        isBlobBacked: true,
        pageUrl: "https://video.example.com/play/3",
        tabId: 1,
        detectedAt: 1000,
      },
    ],
    {
      id: "v2",
      url: baseUrl,
      title: "EP03",
      format: "hls",
      sourceKind: "blob_resolved",
      durationSec: 1800,
      hasAntiLeech: true,
      headers: {},
      isBlobBacked: true,
      pageUrl: "https://video.example.com/play/3",
      tabId: 1,
      detectedAt: 2000,
    }
  );
  assert.equal(merged.length, 1);
  assert.equal(merged[0].variants?.length, 4);
  assert.equal(merged[0].variants?.[1].url, "https://cdn2.example.com/1080p-high.m3u8");
});

test("mergeSniffedMedia: preserves Master playlist when late child variant arrives and upgrades child when Master arrives later", () => {
  const masterUrl = "https://cdn.example.com/vod/ep09/master.m3u8";
  const variant1080Url = "https://cdn.example.com/vod/ep09/1080p/index.m3u8";
  const variant480Url = "https://cdn.example.com/vod/ep09/480p/index.m3u8";
  const masterManifest = "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=6000000,RESOLUTION=1920x1080\n1080p/index.m3u8\n#EXT-X-STREAM-INF:BANDWIDTH=1200000,RESOLUTION=854x480\n480p/index.m3u8";
  const variants = [
    { url: variant1080Url, resolution: "1920x1080", height: 1080, bandwidth: 6000000 },
    { url: variant480Url, resolution: "854x480", height: 480, bandwidth: 1200000 },
  ];

  const masterItem = {
    id: "master-1",
    url: masterUrl,
    title: "EP09",
    format: "hls",
    sourceKind: "blob_resolved",
    resolution: "1920x1080",
    variants,
    hasAntiLeech: true,
    headers: { referer: "https://site.example.com/ep09" },
    isBlobBacked: true,
    blobHint: "HLS 主列表 · 2 档画质 (最高 1920x1080)",
    fingerprint: "master:1920x1080@6000000,854x480@1200000",
    manifestText: masterManifest,
    pageUrl: "https://site.example.com/ep09",
    tabId: 1,
    detectedAt: 1000,
  };

  const lateChild480 = {
    id: "child-480",
    url: variant480Url,
    title: "EP09",
    format: "hls",
    sourceKind: "blob_resolved",
    resolution: "854x480",
    durationSec: 2640,
    hasAntiLeech: true,
    headers: { cookie: "sid=abc" },
    isBlobBacked: true,
    fingerprint: "media:/vod/ep09/480p/seg0.ts|440|2640",
    manifestText: "#EXTM3U\n#EXTINF:6.0,\nseg0.ts",
    pageUrl: "https://site.example.com/ep09",
    tabId: 1,
    detectedAt: 5000,
  };

  // Case A: Master captured first, late 480p child arrives later -> MUST keep Master URL/variants/resolution/fingerprint/manifestText
  const keptMaster = mergeSniffedMedia([masterItem], lateChild480);
  assert.equal(keptMaster.length, 1);
  assert.equal(keptMaster[0].url, masterUrl);
  assert.equal(keptMaster[0].resolution, "1920x1080");
  assert.equal(keptMaster[0].variants?.length, 2);
  assert.equal(keptMaster[0].fingerprint, masterItem.fingerprint);
  assert.equal(keptMaster[0].manifestText, masterManifest);
  assert.equal(keptMaster[0].durationSec, 2640);
  assert.equal(keptMaster[0].headers.referer, "https://site.example.com/ep09");
  assert.equal(keptMaster[0].headers.cookie, "sid=abc");

  // Case B: Child variant captured first, Master arrives later -> MUST upgrade to Master
  const upgraded = mergeSniffedMedia([lateChild480], { ...masterItem, detectedAt: 6000 });
  assert.equal(upgraded.length, 1);
  assert.equal(upgraded[0].url, masterUrl);
  assert.equal(upgraded[0].variants?.length, 2);
  assert.equal(upgraded[0].durationSec, 2640);
  assert.equal(upgraded[0].manifestText, masterManifest);
});

test("parseM3u8Manifest: sums #EXTINF durations and flags <30s ad/bumper streams", () => {
  const shortAd = [
    "#EXTM3U",
    "#EXT-X-VERSION:3",
    "#EXT-X-TARGETDURATION:6",
    "#EXTINF:6.006,",
    "ad_001.ts",
    "#EXTINF:6.006,",
    "ad_002.ts",
    "#EXTINF:5.500,",
    "ad_003.ts",
    "#EXT-X-ENDLIST",
  ].join("\n");

  const adInfo = parseM3u8Manifest(shortAd, "https://cdn.example.com/ad/index.m3u8");
  assert.equal(adInfo.kind, "media");
  assert.equal(adInfo.isMaster, false);
  assert.equal(adInfo.segmentCount, 3);
  assert.equal(adInfo.durationSec, 17.51);
  assert.equal(adInfo.isLive, false);
  assert.equal(adInfo.isLikelyAd, true);
  assert.ok(adInfo.durationSec < MIN_HLS_AD_DURATION_SEC);

  // Exactly 30s should NOT be flagged as ad
  const thirtySec = [
    "#EXTM3U",
    "#EXTINF:10.0,",
    "seg1.ts",
    "#EXTINF:10.0,",
    "seg2.ts",
    "#EXTINF:10.0,",
    "seg3.ts",
    "#EXT-X-ENDLIST",
  ].join("\n");
  const borderline = parseM3u8Manifest(thirtySec, "https://cdn.example.com/clip_1080p.m3u8");
  assert.equal(borderline.kind, "media");
  assert.equal(borderline.durationSec, 30);
  assert.equal(borderline.isLikelyAd, false);
  assert.equal(borderline.resolution, "1920x1080");

  // Full episode with AES-128 encryption
  const fullMovie = [
    "#EXTM3U",
    "#EXT-X-TARGETDURATION:10",
    '#EXT-X-KEY:METHOD=AES-128,URI="enc.key"',
    "#EXTINF:10.0,",
    "s1.ts",
    "#EXTINF:10.0,",
    "s2.ts",
    "#EXTINF:10.0,",
    "s3.ts",
    "#EXTINF:15.5,",
    "s4.ts",
    "#EXT-X-ENDLIST",
  ].join("\n");
  const movieInfo = parseM3u8Manifest(fullMovie, "https://cdn.example.com/movie.m3u8");
  assert.equal(movieInfo.kind, "media");
  assert.equal(movieInfo.durationSec, 45.5);
  assert.equal(movieInfo.segmentCount, 4);
  assert.equal(movieInfo.isLikelyAd, false);
  assert.equal(movieInfo.isEncrypted, true);

  const invalid = parseM3u8Manifest("<!doctype html><html><body>403 Forbidden</body></html>", "https://cdn.example.com/index.m3u8");
  assert.equal(invalid.kind, "invalid");
  assert.equal(invalid.variants.length, 0);
});

test("parseM3u8Manifest: does NOT flag live sliding-window streams (<30s, no #EXT-X-ENDLIST) as ads", () => {
  const liveWindow = [
    "#EXTM3U",
    "#EXT-X-VERSION:3",
    "#EXT-X-TARGETDURATION:4",
    "#EXT-X-MEDIA-SEQUENCE:1042",
    "#EXTINF:4.0,",
    "live_1042.ts",
    "#EXTINF:4.0,",
    "live_1043.ts",
    "#EXTINF:4.0,",
    "live_1044.ts",
  ].join("\n");

  const liveInfo = parseM3u8Manifest(liveWindow, "https://live.example.com/channel/index.m3u8");
  assert.equal(liveInfo.kind, "media");
  assert.equal(liveInfo.isLive, true);
  assert.equal(liveInfo.durationSec, 12);
  assert.equal(liveInfo.segmentCount, 3);
  assert.equal(liveInfo.isLikelyAd, false);
  assert.equal(formatM3u8Hint(liveInfo), "HLS 实时直播流");

  // Explicit VOD playlist under 30s (even before ENDLIST) is still treated as ad/bumper
  const shortVod = [
    "#EXTM3U",
    "#EXT-X-PLAYLIST-TYPE:VOD",
    "#EXTINF:5.0,",
    "bumper_1.ts",
    "#EXTINF:5.0,",
    "bumper_2.ts",
  ].join("\n");
  const vodInfo = parseM3u8Manifest(shortVod, "https://cdn.example.com/bumper.m3u8");
  assert.equal(vodInfo.isLive, false);
  assert.equal(vodInfo.isLikelyAd, true);
});
