import test from "node:test";
import assert from "node:assert/strict";

import { GatewayClient } from "@sniffcast/shared/client";
import {
  formatClockTime,
  formatCountdown,
  formatDelayLabel,
  formatPlatformLabel,
  getRemainingSeconds,
  shouldShowExecutedOfflineNotice,
} from "../src/modules/power/helpers.ts";

test("power formatting helpers render readable platform, delay, and countdown labels", () => {
  assert.equal(formatPlatformLabel("windows"), "Windows");
  assert.equal(formatPlatformLabel("macos"), "macOS");
  assert.equal(formatPlatformLabel("linux"), "Linux");
  assert.equal(formatPlatformLabel("unknown"), "未知系统");

  assert.equal(formatDelayLabel(30), "30 秒");
  assert.equal(formatDelayLabel(900), "15 分钟");
  assert.equal(formatDelayLabel(95), "1 分 35 秒");

  assert.equal(formatCountdown(0), "00:00");
  assert.equal(formatCountdown(30), "00:30");
  assert.equal(formatCountdown(905), "15:05");
  assert.equal(formatCountdown(3661), "1:01:01");

  assert.equal(formatClockTime(0), "");
  assert.match(formatClockTime(1700000000), /^\d{2}:\d{2}:\d{2}$/);
});

test("remaining seconds and executed offline notice handle countdown boundaries cleanly", () => {
  const pending = {
    action: "shutdown",
    label: "关机",
    delay_seconds: 30,
    scheduled_at: 1000,
    execute_at: 1030,
  };

  assert.equal(getRemainingSeconds(null, 1000_000), 0);
  assert.equal(getRemainingSeconds(pending, 1005_200), 25);
  assert.equal(getRemainingSeconds(pending, 1035_000), 0);

  assert.equal(shouldShowExecutedOfflineNotice(pending, true, 1030_000), false);
  assert.equal(shouldShowExecutedOfflineNotice(pending, false, 1010_000), false);
  assert.equal(shouldShowExecutedOfflineNotice(pending, false, 1026_000), true);
  assert.equal(shouldShowExecutedOfflineNotice(pending, false, 1032_000), true);
});

test("GatewayClient host power endpoints call expected routes and payloads", async () => {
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

    await client.getPowerStatus();
    await client.scheduleHostPower({ action: "hibernate", delay_seconds: 1800 });
    await client.cancelHostPower();

    assert.equal(calls.length, 3);
    assert.equal(calls[0].url, "http://192.168.1.9:8000/api/power/status");
    assert.equal(calls[1].url, "http://192.168.1.9:8000/api/power/schedule");
    assert.equal(calls[1].init.method, "POST");
    assert.deepEqual(JSON.parse(calls[1].init.body), {
      action: "hibernate",
      delay_seconds: 1800,
    });
    assert.equal(calls[2].url, "http://192.168.1.9:8000/api/power/cancel");
    assert.equal(calls[2].init.method, "POST");
  } finally {
    globalThis.fetch = origFetch;
  }
});
