import test from "node:test";
import assert from "node:assert/strict";

import {
  MIN_DIRECT_VIDEO_BYTES,
  MIN_HLS_AD_DURATION_SEC,
  detectMediaFormat,
  extractResourceHintUrls,
  formatM3u8Hint,
  inferResolutionFromUrl,
  mergeSniffedMedia,
  parseContentRangeTotal,
  parseM3u8Manifest,
  shouldCaptureMediaRequest,
  toMediaVariants,
} from "../src/lib/sniffer/index.ts";

import {
  cleanYouTubeTitle,
  extractSizeFromMagnetLabel,
  formatStreamHealthLine,
  dedupeMagnets,
  extractMagnetsFromText,
  parseMagnetUri,
  parseYouTubeUrl,
} from "../../../packages/shared/src/parsers.ts";
import { isLoopbackGatewayUrl } from "../../../packages/shared/src/client.ts";

test("stream health keeps speed visible before the first segment and at the prefetch cap", () => {
  const hls = { mode: "hls", buffer_sec: 0, buffer_pct: 0, speed_bps: 204800 };
  assert.match(formatStreamHealthLine(hls), /0 秒.*200 KB\/s/);
  const paused = { ...hls, buffer_sec: 180, buffer_pct: 100, speed_bps: 0, prefetch_paused: true };
  assert.match(formatStreamHealthLine(paused), /180 秒.*0 B\/s.*暂停/);
  assert.match(formatStreamHealthLine({ mode: "mkv", buffer_pct: 32, speed_bps: 0 }), /32%.*0 B\/s/);
  const mkv = { mode: "mkv", height: 2160, buffer_sec: 15, buffer_pct: 12,
    speed_bps: 2097152, speed_ratio: 1.25 };
  assert.match(formatStreamHealthLine(mkv), /15 秒.*2.0 MB\/s.*1.25×/);
  assert.doesNotMatch(formatStreamHealthLine({ ...mkv, prefetch_paused: true }), /×/);
  assert.doesNotMatch(formatStreamHealthLine({ ...mkv, complete: true }), /×/);
});

// ============================================================================
// 1. HLS (.m3u8) Master & Media Playlist Parsing + <30s Ad Filtering
// ============================================================================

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

test("isLoopbackGatewayUrl: accepts only http loopback hosts", () => {
  assert.equal(isLoopbackGatewayUrl("http://127.0.0.1:8000"), true);
  assert.equal(isLoopbackGatewayUrl("http://localhost:8000"), true);
  assert.equal(isLoopbackGatewayUrl("http://[::1]:8000"), true);
  assert.equal(isLoopbackGatewayUrl("http://127.0.0.1"), true);

  assert.equal(isLoopbackGatewayUrl("https://127.0.0.1:8000"), false);
  assert.equal(isLoopbackGatewayUrl("http://192.168.31.10:8000"), false);
  assert.equal(isLoopbackGatewayUrl("https://evil.example.com"), false);
  assert.equal(isLoopbackGatewayUrl("not-a-url"), false);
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

// ============================================================================
// 2. URL + Content-Type Media Detection & Filtering
// ============================================================================

test("detectMediaFormat: recognizes fixed extensions and extensionless dynamic Content-Types", () => {
  // Fixed extensions
  assert.equal(detectMediaFormat("https://cdn.example.com/video/movie.mp4?token=123", ""), "mp4");
  assert.equal(detectMediaFormat("https://cdn.example.com/hls/master.m3u8?auth=abc", ""), "hls");
  assert.equal(detectMediaFormat("https://cdn.example.com/vod/film.mkv", ""), "mkv");
  assert.equal(detectMediaFormat("https://cdn.example.com/live/room.flv", ""), "flv");
  assert.equal(detectMediaFormat("https://cdn.example.com/dash/manifest.mpd", ""), "dash");

  // Extensionless dynamic video APIs via Content-Type
  assert.equal(
    detectMediaFormat("https://api.example.com/v1/play?id=9981", "video/mp4; charset=binary"),
    "mp4"
  );
  assert.equal(
    detectMediaFormat("https://api.example.com/stream/882", "application/vnd.apple.mpegurl"),
    "hls"
  );
  assert.equal(
    detectMediaFormat("https://api.example.com/stream/883", "application/x-mpegurl"),
    "hls"
  );
  assert.equal(
    detectMediaFormat("https://api.example.com/dash/102", "application/dash+xml"),
    "dash"
  );
  assert.equal(
    detectMediaFormat("https://api.example.com/stream/webm", "video/webm"),
    "other"
  );

  // Exclusions: HLS/DASH segments, encryption keys, images, scripts, HTML error pages
  assert.equal(detectMediaFormat("https://cdn.example.com/hls/seg_001.ts", "video/mp2t"), null);
  assert.equal(detectMediaFormat("https://cdn.example.com/hls/seg_001.ts?ref=index.m3u8", ""), null);
  assert.equal(detectMediaFormat("https://cdn.example.com/dash/chunk_01.m4s", "video/iso.segment"), null);
  assert.equal(detectMediaFormat("https://cdn.example.com/hls/aes.key", "application/octet-stream"), null);
  assert.equal(detectMediaFormat("https://cdn.example.com/api/seg", "video/mp2t"), null);
  assert.equal(detectMediaFormat("https://cdn.example.com/movie.mp4", "text/html; charset=utf-8"), null);
  assert.equal(detectMediaFormat("blob:https://example.com/550e8400-e29b", "video/mp4"), null);
});

test("shouldCaptureMediaRequest: enforces <1MB exclusion, Content-Range total size, and host filters", () => {
  // Tiny <1MB decorative MP4 excluded
  const tinyMp4 = shouldCaptureMediaRequest({
    url: "https://cdn.example.com/bg-loop.mp4",
    contentType: "video/mp4",
    contentLength: 350_000,
    statusCode: 200,
  });
  assert.equal(tinyMp4.capture, false);
  assert.equal(tinyMp4.reason, "below_min_size");

  // >= 1MB MP4 captured
  const realMp4 = shouldCaptureMediaRequest({
    url: "https://api.example.com/video/stream?id=42",
    contentType: "video/mp4",
    contentLength: MIN_DIRECT_VIDEO_BYTES + 1024,
    statusCode: 200,
  });
  assert.equal(realMp4.capture, true);
  assert.equal(realMp4.format, "mp4");

  // 206 Partial Content: 512KB chunk of a 150MB MP4 must be captured using Content-Range total!
  assert.equal(parseContentRangeTotal("bytes 0-524287/157286400"), 157286400);
  const partialMp4 = shouldCaptureMediaRequest({
    url: "https://cdn.example.com/movie.mp4",
    contentType: "video/mp4",
    contentLength: 524_288,
    contentRange: "bytes 0-524287/157286400",
    statusCode: 206,
  });
  assert.equal(partialMp4.capture, true);
  assert.equal(partialMp4.effectiveSizeBytes, 157286400);

  // Small .m3u8 playlist (<1MB) MUST still be captured
  const smallPlaylist = shouldCaptureMediaRequest({
    url: "https://cdn.example.com/hls/master.m3u8",
    contentType: "application/vnd.apple.mpegurl",
    contentLength: 2048,
    statusCode: 200,
  });
  assert.equal(smallPlaylist.capture, true);
  assert.equal(smallPlaylist.format, "hls");

  // Local gateway and YouTube googlevideo chunks skipped
  assert.equal(
    shouldCaptureMediaRequest({
      url: "http://127.0.0.1:8000/api/stream/test.mp4",
      contentType: "video/mp4",
      contentLength: 10_000_000,
    }).capture,
    false
  );
  assert.equal(
    shouldCaptureMediaRequest({
      url: "https://rr3---sn-abc.googlevideo.com/videoplayback?id=123",
      contentType: "video/mp4",
      contentLength: 5_000_000,
      pageUrl: "https://www.youtube.com/watch?v=LXb3EKWsInQ",
    }).capture,
    false
  );
});

test("extractResourceHintUrls & mergeSniffedMedia: correlates resource hints and merges metadata", () => {
  const hints = extractResourceHintUrls([
    "https://cdn.example.com/app.js",
    "https://cdn.example.com/hls/seg1.ts",
    "https://cdn.example.com/hls/master.m3u8?k=1",
    "https://cdn.example.com/hls/master.m3u8?k=1", // duplicate
    "https://cdn.example.com/vod/trailer.mp4",
    "https://cdn.example.com/dash/stream.mpd",
  ]);
  assert.equal(hints.length, 3);
  assert.deepEqual(
    hints.map((h) => h.format),
    ["hls", "mp4", "dash"]
  );

  assert.equal(inferResolutionFromUrl("https://cdn.example.com/vod/ep01_2160p.m3u8"), "3840x2160");
  assert.equal(inferResolutionFromUrl("https://cdn.example.com/vod/1920x1080/index.m3u8"), "1920x1080");

  const merged = mergeSniffedMedia(
    [
      {
        id: "m1",
        url: "https://cdn.example.com/hls/master.m3u8",
        title: "Demo",
        format: "hls",
        sourceKind: "blob_resolved",
        hasAntiLeech: true,
        headers: { referer: "https://site.example.com/" },
        isBlobBacked: true,
        pageUrl: "https://site.example.com/",
        tabId: 1,
        detectedAt: 1000,
      },
    ],
    {
      id: "m2",
      url: "https://cdn.example.com/hls/master.m3u8",
      title: "Demo",
      format: "hls",
      sourceKind: "blob_resolved",
      resolution: "1920x1080",
      durationSec: 2700,
      hasAntiLeech: false,
      headers: {},
      isBlobBacked: true,
      pageUrl: "https://site.example.com/",
      tabId: 1,
      detectedAt: 2000,
    }
  );
  assert.equal(merged.length, 1);
  assert.equal(merged[0].resolution, "1920x1080");
  assert.equal(merged[0].durationSec, 2700);
  assert.equal(merged[0].headers.referer, "https://site.example.com/");
});

// ============================================================================
// 3. YouTube URL Parsing
// ============================================================================

test("parseYouTubeUrl: handles /watch?v=, youtu.be/, /shorts/, /live/ and cleans titles", () => {
  const watch = parseYouTubeUrl(
    "https://www.youtube.com/watch?v=LXb3EKWsInQ&t=42s&list=PL123",
    "(2) COSTA RICA IN 4K 60fps HDR - YouTube"
  );
  assert.ok(watch);
  assert.equal(watch.videoId, "LXb3EKWsInQ");
  assert.equal(watch.url, "https://www.youtube.com/watch?v=LXb3EKWsInQ");
  assert.equal(watch.title, "COSTA RICA IN 4K 60fps HDR");

  const shortLink = parseYouTubeUrl("https://youtu.be/dQw4w9WgXcQ?si=abcdef");
  assert.ok(shortLink);
  assert.equal(shortLink.videoId, "dQw4w9WgXcQ");

  const shorts = parseYouTubeUrl(
    "https://www.youtube.com/shorts/abcDEF_1234/",
    "Cool Short - YouTube"
  );
  assert.ok(shorts);
  assert.equal(shorts.videoId, "abcDEF_1234");
  assert.equal(shorts.title, "Cool Short");

  const live = parseYouTubeUrl("https://m.youtube.com/live/jfKfPfyJRdk?feature=share");
  assert.ok(live);
  assert.equal(live.videoId, "jfKfPfyJRdk");

  assert.equal(cleanYouTubeTitle("(15) Lo-Fi Beats - YouTube Music"), "Lo-Fi Beats");

  // Non-video pages must return null
  assert.equal(parseYouTubeUrl("https://www.youtube.com/"), null);
  assert.equal(parseYouTubeUrl("https://www.youtube.com/results?search_query=4k"), null);
  assert.equal(parseYouTubeUrl("https://www.youtube.com/watch"), null);
  assert.equal(parseYouTubeUrl("https://example.com/watch?v=LXb3EKWsInQ"), null);
});

// ============================================================================
// 4. Magnet & Torrent Parsing (40-char hex + 32-char base32, dn=, xl=, dedupe)
// ============================================================================

test("parseMagnetUri: parses 40-char hex & 32-char base32 hashes, dn=, xl=, and rejects invalid hashes", () => {
  const hexHash = "a1b2c3d4e5f67890abcdef1234567890abcdef12";
  const hexMag = parseMagnetUri(
    `magnet:?xt=urn:btih:${hexHash}&dn=Interstellar+2014+2160p+UHD&xl=21474836480`
  );
  assert.ok(hexMag);
  assert.equal(hexMag.infoHash, hexHash.toUpperCase());
  assert.equal(hexMag.id, `mag_${hexHash.toUpperCase()}`);
  assert.equal(hexMag.displayName, "Interstellar 2014 2160p UHD");
  assert.equal(hexMag.sizeText, "20.0 GB");

  // 32-char RFC4648 base32 infohash (A-Z, 2-7) with dn= BEFORE xt=
  const base32Hash = "mfzwi3dbonsg45lmnvwwk3tun5sg45lm";
  const b32Mag = parseMagnetUri(
    `magnet:?dn=Ubuntu%2024.04%20ISO&xt=urn:btih:${base32Hash}&xl=5368709120`,
    "manual"
  );
  assert.ok(b32Mag);
  assert.equal(b32Mag.infoHash, base32Hash.toUpperCase());
  assert.equal(b32Mag.displayName, "Ubuntu 24.04 ISO");
  assert.equal(b32Mag.sizeText, "5.0 GB");
  assert.equal(b32Mag.source, "manual");

  // Reject invalid hash lengths or non-base32 chars (0/1/8/9) in 32-char hash
  assert.equal(parseMagnetUri("magnet:?xt=urn:btih:short12345"), null);
  assert.equal(
    parseMagnetUri("magnet:?xt=urn:btih:01890189018901890189018901890189"),
    null
  );
});

test("extractMagnetsFromText & dedupeMagnets: extracts hex + base32 from text and deduplicates cleanly", () => {
  const hexLower = "1234567890abcdef1234567890abcdef12345678";
  const hexUpper = hexLower.toUpperCase();
  const base32 = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP";

  const pageText = `
    Download 1: magnet:?xt=urn:btih:${hexLower}.
    Mirror (with name): (magnet:?xt=urn:btih:${hexUpper}&dn=Dune.Part.Two.4K&xl=16106127360)
    Legacy Base32: magnet:?dn=Classic.Film&xt=urn:btih:${base32.toLowerCase()},
  `;

  const extracted = extractMagnetsFromText(pageText);
  assert.equal(extracted.length, 2);

  // Dedupe must normalize uppercase and preserve richer displayName + sizeText
  const first = extracted.find((m) => m.infoHash === hexUpper);
  assert.ok(first);
  assert.equal(first.displayName, "Dune.Part.Two.4K");
  assert.equal(first.sizeText, "15.0 GB");

  const second = extracted.find((m) => m.infoHash === base32);
  assert.ok(second);
  assert.equal(second.displayName, "Classic.Film");

  // Explicit dedupeMagnets check across mixed cases
  const dupes = dedupeMagnets([
    parseMagnetUri(`magnet:?xt=urn:btih:${hexLower}`),
    parseMagnetUri(`magnet:?xt=urn:btih:${hexUpper}&dn=Better+Title`),
  ]);
  assert.equal(dupes.length, 1);
  assert.equal(dupes[0].infoHash, hexUpper);
  assert.equal(dupes[0].displayName, "Better Title");
});

test("extractSizeFromMagnetLabel: extracts bracketed [3.1G] and explicit 15.6GB sizes without 5G false positives", () => {
  assert.equal(
    extractSizeFromMagnetLabel(
      "The Odyssey (2026) 1080p BluRay x264 5.1 YTS YIFY[3.1G]"
    ),
    "3.1 GB"
  );
  assert.equal(
    extractSizeFromMagnetLabel("奥德赛.The.Odyssey.2026.HD1080P.英语中字【4.1G】"),
    "4.1 GB"
  );
  assert.equal(
    extractSizeFromMagnetLabel("Movie.2026.2160p.WEB-DL.15.6GB.mkv"),
    "15.6 GB"
  );
  assert.equal(extractSizeFromMagnetLabel("5G时代.2024.1080p.mp4"), undefined);

  const hex = "27DAFE2828036F091D63293DCE0DB0BB148C5172";
  const parsedWithBracketSize = parseMagnetUri(
    `magnet:?xt=urn:btih:${hex}&dn=The+Odyssey+%282026%29+1080p+%5B3.1G%5D`
  );
  assert.ok(parsedWithBracketSize);
  assert.equal(parsedWithBracketSize.sizeText, "3.1 GB");
});

test("CDN failover (?avoid=...) & noReferrer hints: retroactive performance hint does not clobber newer webRequest failover URL", () => {
  const deadInitialUrl = "https://oss.douyinbit.com/m3u8/tok_initial.m3u8";
  const healthyFailoverUrl =
    "https://oss.douyinbit.com/m3u8/tok_failover.m3u8?avoid=anB3MDEuZGlnLmRvdXlpbmJpdC50b3A";
  const sharedFp = "media:/dongmanju/415f18da0581/142500000.ts|209|1248";

  // 1) webRequest captures initial URL, then player auto-switches to ?avoid= failover URL
  let media = mergeSniffedMedia([], {
    id: "wr_1",
    url: deadInitialUrl,
    title: "凡人修仙传 - 第1集",
    format: "hls",
    sourceKind: "blob_resolved",
    durationSec: 1248,
    hasAntiLeech: true,
    headers: { referer: "https://www.4kvm.net/" },
    isBlobBacked: true,
    fingerprint: sharedFp,
    pageUrl: "https://www.4kvm.net/play/cgzq7f3tf",
    tabId: 7,
    detectedAt: 1_700_000_010_000,
  });
  media = mergeSniffedMedia(media, {
    id: "wr_2",
    url: healthyFailoverUrl,
    title: "凡人修仙传 - 第1集",
    format: "hls",
    sourceKind: "blob_resolved",
    durationSec: 1248,
    hasAntiLeech: true,
    headers: { referer: "https://www.4kvm.net/" },
    isBlobBacked: true,
    fingerprint: sharedFp,
    pageUrl: "https://www.4kvm.net/play/cgzq7f3tf",
    tabId: 7,
    detectedAt: 1_700_000_020_000,
  });
  assert.equal(media.length, 1);
  assert.equal(media[0].url, healthyFailoverUrl);

  // 2) User opens popup -> retroactive performance resource hint for deadInitialUrl (detectedAt: 1) arrives
  media = mergeSniffedMedia(media, {
    id: "hint_old",
    url: deadInitialUrl,
    title: "凡人修仙传 - 第1集",
    format: "hls",
    sourceKind: "blob_resolved",
    durationSec: 1248,
    resolution: "1920x1080",
    hasAntiLeech: true,
    headers: { referer: "https://www.4kvm.net/play/cgzq7f3tf" },
    isBlobBacked: true,
    fingerprint: sharedFp,
    pageUrl: "https://www.4kvm.net/play/cgzq7f3tf",
    tabId: 7,
    detectedAt: 1,
  });
  assert.equal(media.length, 1);
  assert.equal(media[0].url, healthyFailoverUrl);
  assert.equal(media[0].resolution, "1920x1080");

  // 3) extractResourceHintUrls propagates noReferrer for iframe players with <meta name="referrer" content="never">
  const noRefHints = extractResourceHintUrls(
    ["https://v.gsuus.com/play/av28vDXa/index.m3u8"],
    "https://www.cilixiong.org/movie/4750.html",
    { noReferrer: true }
  );
  assert.equal(noRefHints.length, 1);
  assert.equal(noRefHints[0].noReferrer, true);
});
