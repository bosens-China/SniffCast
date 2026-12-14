import test from "node:test";
import assert from "node:assert/strict";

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
