import test from "node:test";
import assert from "node:assert/strict";

import {
  MIN_DIRECT_VIDEO_BYTES,
  detectMediaFormat,
  extractResourceHintUrls,
  inferResolutionFromUrl,
  mergeSniffedMedia,
  parseContentRangeTotal,
  shouldCaptureMediaRequest,
} from "../src/lib/sniffer/index.ts";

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
