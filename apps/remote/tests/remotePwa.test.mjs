import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  THEME_COLOR_DARK,
  THEME_COLOR_LIGHT,
  canReadClipboard,
  clearLaunchIntentFromUrl,
  isIosMobileDevice,
  isStandaloneDisplayMode,
  parseLaunchIntent,
  readClipboardText,
  subscribePageWakeUp,
  syncThemeColorMeta,
  triggerHaptic,
} from "../src/modules/pwa/helpers.ts";
import {
  REMOTE_AUTO_SCAN_COOLDOWN_MS,
  resolveScanOutcome,
  shouldTriggerSilentScan,
} from "../src/modules/devices/helpers.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PUBLIC_DIR = path.resolve(__dirname, "../public");

function withGlobals(overrides, fn) {
  const saved = new Map();
  for (const [key, value] of Object.entries(overrides)) {
    saved.set(key, Object.getOwnPropertyDescriptor(globalThis, key));
    Object.defineProperty(globalThis, key, {
      configurable: true,
      writable: true,
      value,
    });
  }
  const restore = () => {
    for (const [key, desc] of saved.entries()) {
      if (desc) {
        Object.defineProperty(globalThis, key, desc);
      } else {
        delete globalThis[key];
      }
    }
  };
  try {
    const result = fn();
    if (result && typeof result.then === "function") {
      return result.finally(restore);
    }
    restore();
    return result;
  } catch (err) {
    restore();
    throw err;
  }
}

test("parseLaunchIntent handles direct HTTP(S) URLs and magnet links", () => {
  assert.deepEqual(
    parseLaunchIntent("?url=https%3A%2F%2Fwww.youtube.com%2Fwatch%3Fv%3DdQw4w9WgXcQ"),
    {
      section: "sniff",
      sniffUrl: "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    }
  );

  assert.deepEqual(
    parseLaunchIntent("?url=magnet%3A%3Fxt%3Durn%3Abtih%3A0123456789abcdef%26dn%3DMovie"),
    {
      section: "sniff",
      sniffUrl: "magnet:?xt=urn:btih:0123456789abcdef&dn=Movie",
    }
  );
});

test("parseLaunchIntent extracts embedded URLs and magnets from share_target text", () => {
  assert.deepEqual(
    parseLaunchIntent(
      `?title=${encodeURIComponent("精彩片段")}&text=${encodeURIComponent("推荐观看 https://youtu.be/abc123。")}`
    ),
    {
      section: "sniff",
      sniffUrl: "https://youtu.be/abc123",
    }
  );

  assert.deepEqual(
    parseLaunchIntent(
      `?text=${encodeURIComponent("磁力地址：magnet:?xt=urn:btih:deadbeef&tr=udp://tracker.example:80，拿走不谢")}`
    ),
    {
      section: "sniff",
      sniffUrl: "magnet:?xt=urn:btih:deadbeef&tr=udp://tracker.example:80",
    }
  );

  // Preserves balanced parentheses in URL while trimming trailing outer closing paren
  assert.deepEqual(
    parseLaunchIntent(
      `?text=${encodeURIComponent("(https://example.com/wiki/Film_(2024))")}`
    ),
    {
      section: "sniff",
      sniffUrl: "https://example.com/wiki/Film_(2024)",
    }
  );
});

test("parseLaunchIntent handles plain text search queries, section shortcuts, and empty input", () => {
  assert.deepEqual(
    parseLaunchIntent(`?text=${encodeURIComponent("流浪地球")}`),
    {
      section: "discover",
      searchQuery: "流浪地球",
    }
  );

  assert.deepEqual(
    parseLaunchIntent(`?title=${encodeURIComponent("星际穿越")}`),
    {
      section: "discover",
      searchQuery: "星际穿越",
    }
  );

  assert.deepEqual(parseLaunchIntent("?section=history"), { section: "history" });
  assert.deepEqual(parseLaunchIntent("section=discover"), { section: "discover" });
  assert.deepEqual(parseLaunchIntent("?section=sniff"), { section: "sniff" });

  // Respect explicit section override when combined with shared payload
  assert.deepEqual(
    parseLaunchIntent("?section=history&url=https://example.com/v.m3u8"),
    {
      section: "history",
      sniffUrl: "https://example.com/v.m3u8",
    }
  );

  // Invalid section or empty/unrelated query returns empty object
  assert.deepEqual(parseLaunchIntent("?section=unknown"), {});
  assert.deepEqual(parseLaunchIntent(""), {});
  assert.deepEqual(parseLaunchIntent("?"), {});
  assert.deepEqual(parseLaunchIntent("?foo=bar"), {});
});

test("clearLaunchIntentFromUrl removes only consumed intent params", () => {
  const replaced = [];
  withGlobals(
    {
      window: {
        location: {
          href: "https://remote.lan/?section=sniff&url=https%3A%2F%2Fa.b%2Fc&keep=1#top",
        },
        history: {
          state: { from: "test" },
          replaceState(state, _title, url) {
            replaced.push({ state, url });
          },
        },
      },
    },
    () => {
      clearLaunchIntentFromUrl();
    }
  );
  assert.deepEqual(replaced, [{ state: { from: "test" }, url: "/?keep=1#top" }]);

  // No-op when URL has no launch intent params
  const untouched = [];
  withGlobals(
    {
      window: {
        location: { href: "https://remote.lan/?keep=1" },
        history: {
          state: null,
          replaceState(_s, _t, url) {
            untouched.push(url);
          },
        },
      },
    },
    () => {
      clearLaunchIntentFromUrl();
    }
  );
  assert.deepEqual(untouched, []);
});

test("syncThemeColorMeta updates existing tag or appends one when absent", () => {
  const existing = { name: "theme-color", content: THEME_COLOR_DARK };
  withGlobals(
    {
      document: {
        querySelector: (sel) => (sel === 'meta[name="theme-color"]' ? existing : null),
      },
    },
    () => {
      syncThemeColorMeta("light");
      assert.equal(existing.content, THEME_COLOR_LIGHT);
      syncThemeColorMeta("dark");
      assert.equal(existing.content, THEME_COLOR_DARK);
    }
  );

  const appended = [];
  withGlobals(
    {
      document: {
        querySelector: () => null,
        createElement: (tag) => ({ tag, name: "", content: "" }),
        head: { appendChild: (el) => appended.push(el) },
      },
    },
    () => {
      syncThemeColorMeta("light");
    }
  );
  assert.equal(appended.length, 1);
  assert.equal(appended[0].name, "theme-color");
  assert.equal(appended[0].content, THEME_COLOR_LIGHT);
});

test("device, display mode, haptic, and clipboard helpers respect secure context", async () => {
  let vibrated = null;
  await withGlobals(
    {
      window: {
        isSecureContext: false,
        navigator: { standalone: false },
        matchMedia: () => ({ matches: false }),
      },
      navigator: {
        userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)",
        platform: "iPhone",
        maxTouchPoints: 5,
        vibrate: (ms) => {
          vibrated = ms;
          return true;
        },
        clipboard: {
          readText: async () => "https://example.com/secret",
        },
      },
    },
    async () => {
      assert.equal(isStandaloneDisplayMode(), false);
      assert.equal(isIosMobileDevice(), true);
      assert.equal(canReadClipboard(), false);
      assert.equal(await readClipboardText(), "");
      triggerHaptic(15);
      assert.equal(vibrated, null);
    }
  );

  await withGlobals(
    {
      window: {
        isSecureContext: true,
        navigator: { standalone: true },
        matchMedia: () => ({ matches: false }),
      },
      navigator: {
        userAgent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
        platform: "MacIntel",
        maxTouchPoints: 5,
        vibrate: (ms) => {
          vibrated = ms;
          return true;
        },
        clipboard: {
          readText: async () => "https://youtu.be/test",
        },
      },
    },
    async () => {
      assert.equal(isStandaloneDisplayMode(), true);
      assert.equal(isIosMobileDevice(), true);
      assert.equal(canReadClipboard(), true);
      assert.equal(await readClipboardText(), "https://youtu.be/test");
      triggerHaptic(18);
      assert.equal(vibrated, 18);
    }
  );
});

test("subscribePageWakeUp reacts to visible visibilitychange, pageshow, and online", () => {
  const docListeners = new Map();
  const winListeners = new Map();
  let visibilityState = "visible";
  let wakeCount = 0;

  withGlobals(
    {
      document: {
        get visibilityState() {
          return visibilityState;
        },
        addEventListener: (ev, fn) => docListeners.set(ev, fn),
        removeEventListener: (ev) => docListeners.delete(ev),
      },
      window: {
        addEventListener: (ev, fn) => winListeners.set(ev, fn),
        removeEventListener: (ev) => winListeners.delete(ev),
      },
    },
    () => {
      const unsubscribe = subscribePageWakeUp(() => {
        wakeCount += 1;
      });
      visibilityState = "hidden";
      docListeners.get("visibilitychange")();
      assert.equal(wakeCount, 0);

      visibilityState = "visible";
      docListeners.get("visibilitychange")();
      winListeners.get("pageshow")();
      winListeners.get("online")();
      assert.equal(wakeCount, 3);

      unsubscribe();
      assert.equal(docListeners.size, 0);
      assert.equal(winListeners.size, 0);
    }
  );
});

test("PWA manifest and generated PNG icons have valid metadata and dimensions", () => {
  const manifest = JSON.parse(
    fs.readFileSync(path.join(PUBLIC_DIR, "manifest.json"), "utf8")
  );
  assert.equal(manifest.id, "/");
  assert.equal(manifest.scope, "/");
  assert.equal(manifest.start_url, "/");
  assert.equal(manifest.display, "standalone");
  assert.deepEqual(manifest.display_override, ["standalone", "minimal-ui"]);
  assert.equal(manifest.share_target.action, "/");
  assert.equal(manifest.share_target.method, "GET");
  assert.equal(manifest.shortcuts.length, 3);

  const expectedPngs = [
    ["icons/icon-192.png", 192, 192],
    ["icons/icon-512.png", 512, 512],
    ["icons/icon-maskable-512.png", 512, 512],
    ["icons/apple-touch-icon.png", 180, 180],
  ];
  for (const [relPath, w, h] of expectedPngs) {
    const buf = fs.readFileSync(path.join(PUBLIC_DIR, relPath));
    assert.deepEqual([...buf.subarray(0, 8)], [137, 80, 78, 71, 13, 10, 26, 10]);
    assert.equal(buf.readUInt32BE(16), w);
    assert.equal(buf.readUInt32BE(20), h);
  }
});

test("shouldTriggerSilentScan respects connection state, scanning flag, and cooldown", () => {
  assert.equal(
    shouldTriggerSilentScan({
      hasSelectedDevice: false,
      connected: false,
      scanning: false,
      lastAttemptAt: 0,
      now: 1000,
    }),
    true
  );
  // Already connected -> skip silent scan
  assert.equal(
    shouldTriggerSilentScan({
      hasSelectedDevice: true,
      connected: true,
      scanning: false,
      lastAttemptAt: 0,
      now: 1000,
    }),
    false
  );
  // Selected but disconnected -> allow silent scan after cooldown
  assert.equal(
    shouldTriggerSilentScan({
      hasSelectedDevice: true,
      connected: false,
      scanning: false,
      lastAttemptAt: 1000,
      now: 1000 + REMOTE_AUTO_SCAN_COOLDOWN_MS - 1,
    }),
    false
  );
  assert.equal(
    shouldTriggerSilentScan({
      hasSelectedDevice: true,
      connected: false,
      scanning: false,
      lastAttemptAt: 1000,
      now: 1000 + REMOTE_AUTO_SCAN_COOLDOWN_MS,
    }),
    true
  );
  // Already scanning -> skip
  assert.equal(
    shouldTriggerSilentScan({
      hasSelectedDevice: false,
      connected: false,
      scanning: true,
      lastAttemptAt: 0,
      now: 1000,
    }),
    false
  );
});

test("resolveScanOutcome auto-casts for selected or single device and prompts for multiple/empty", () => {
  const tvA = { udn: "u1", name: "TV A", model_name: "", manufacturer: "", location: "http://tv-a", ip: "192.168.1.2", has_av_transport: true, has_rendering_control: true, preferred: true };
  const tvB = { udn: "u2", name: "TV B", model_name: "", manufacturer: "", location: "http://tv-b", ip: "192.168.1.3", has_av_transport: true, has_rendering_control: true, preferred: false };

  assert.deepEqual(resolveScanOutcome({ devices: [tvA, tvB], selected: tvA }), {
    action: "cast",
    device: tvA,
    needsSelect: false,
  });
  assert.deepEqual(resolveScanOutcome({ devices: [tvA], selected: null }), {
    action: "cast",
    device: tvA,
    needsSelect: true,
  });
  assert.deepEqual(resolveScanOutcome({ devices: [tvA, tvB], selected: null }), {
    action: "pick",
    reason: "multiple",
  });
  assert.deepEqual(resolveScanOutcome({ devices: [], selected: null }), {
    action: "pick",
    reason: "empty",
  });
  assert.deepEqual(resolveScanOutcome(null), {
    action: "pick",
    reason: "empty",
  });
});
