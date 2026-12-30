import test from "node:test";
import assert from "node:assert/strict";

import {
  cancelExtensionPendingCast,
  consumeExtensionPendingCast,
  ensureDeviceForCast,
  resolveExtensionScanOutcome,
  resolveTargetDeviceForTab,
} from "../src/store/deviceGate.ts";
import { createDeviceActions } from "../src/store/actions/deviceActions.ts";

function makeDevice(name, location) {
  return {
    udn: `uuid:${name}`,
    name,
    model_name: "Smart TV",
    manufacturer: "TV",
    location,
    ip: "192.168.1.10",
    has_av_transport: true,
    has_rendering_control: true,
    preferred: false,
  };
}

function createHarness(initial = {}) {
  const toasts = [];
  const state = {
    gatewayOnline: true,
    devices: [],
    selectedDevice: null,
    pendingCast: null,
    settingsOpen: false,
    showToast: (text, tone = "info") => toasts.push({ text, tone }),
    scanDevices: async () => {},
    selectDevice: async () => {},
    ...initial,
  };
  const set = (partial) => {
    const patch = typeof partial === "function" ? partial(state) : partial;
    Object.assign(state, patch);
  };
  const get = () => state;
  return { state, toasts, set, get };
}

test("resolveExtensionScanOutcome distinguishes selected, single, multiple, and empty", () => {
  const tv1 = makeDevice("TV 1", "http://tv1/desc.xml");
  const tv2 = makeDevice("TV 2", "http://tv2/desc.xml");

  assert.deepEqual(resolveExtensionScanOutcome([tv1, tv2], tv1), {
    action: "cast",
    device: tv1,
    needsSelect: false,
  });
  assert.deepEqual(resolveExtensionScanOutcome([tv1], null), {
    action: "cast",
    device: tv1,
    needsSelect: true,
  });
  assert.deepEqual(resolveExtensionScanOutcome([tv1, tv2], null), {
    action: "pick",
    reason: "multiple",
  });
  assert.deepEqual(resolveExtensionScanOutcome([], null), {
    action: "pick",
    reason: "empty",
  });
});

test("ensureDeviceForCast scans silently and auto-casts when a TV is found", async () => {
  const tv1 = makeDevice("Living Room TV", "http://tv1/desc.xml");
  let castCalls = 0;
  const h = createHarness({
    scanDevices: async () => {
      h.state.devices = [tv1];
      h.state.selectedDevice = tv1;
    },
  });

  await ensureDeviceForCast(h.set, h.get, "Sample Video", async () => {
    castCalls += 1;
  });

  assert.equal(castCalls, 1);
  assert.equal(h.state.pendingCast, null);
});

test("ensureDeviceForCast waits in selecting state on multiple TVs and resumes once chosen", async () => {
  const tv1 = makeDevice("Living Room TV", "http://tv1/desc.xml");
  const tv2 = makeDevice("Bedroom TV", "http://tv2/desc.xml");
  let castCalls = 0;
  const h = createHarness({
    scanDevices: async () => {
      h.state.devices = [tv1, tv2];
      h.state.selectedDevice = null;
    },
  });

  await ensureDeviceForCast(h.set, h.get, "Episode 1", async () => {
    castCalls += 1;
  });

  assert.equal(castCalls, 0);
  assert.deepEqual(h.state.pendingCast, { label: "Episode 1", phase: "selecting" });

  // User picks a TV -> consumes pending cast seamlessly
  h.state.selectedDevice = tv2;
  const consumed = await consumeExtensionPendingCast(h.set, h.get, {
    onlyWhenSelecting: true,
  });
  assert.equal(consumed, true);
  assert.equal(castCalls, 1);
  assert.equal(h.state.pendingCast, null);
});

test("cancelExtensionPendingCast prevents stale cast from firing later", async () => {
  const tv1 = makeDevice("Living Room TV", "http://tv1/desc.xml");
  let castCalls = 0;
  const h = createHarness({
    scanDevices: async () => {
      h.state.devices = [];
      h.state.selectedDevice = null;
    },
  });

  await ensureDeviceForCast(h.set, h.get, "Late TV Movie", async () => {
    castCalls += 1;
  });
  assert.deepEqual(h.state.pendingCast, { label: "Late TV Movie", phase: "selecting" });

  cancelExtensionPendingCast(h.set);
  assert.equal(h.state.pendingCast, null);

  h.state.selectedDevice = tv1;
  const consumed = await consumeExtensionPendingCast(h.set, h.get, {
    onlyWhenSelecting: true,
  });
  assert.equal(consumed, false);
  assert.equal(castCalls, 0);
});

test("resolveTargetDeviceForTab: returns null when 2+ unfamiliar TVs exist and fallbackSelected is null (R1)", () => {
  const tv1 = makeDevice("Living Room TV", "http://tv1/desc.xml");
  const tv2 = makeDevice("Bedroom TV", "http://tv2/desc.xml");

  const picked = resolveTargetDeviceForTab({
    tabId: 10,
    devices: [tv1, tv2],
    fallbackSelected: null,
    tabDeviceSelections: {},
    tabCastSessions: [],
  });
  assert.equal(picked, null);

  // Explicit per-tab selection still wins
  const explicit = resolveTargetDeviceForTab({
    tabId: 10,
    devices: [tv1, tv2],
    fallbackSelected: null,
    tabDeviceSelections: { 10: tv2.location },
    tabCastSessions: [],
  });
  assert.equal(explicit?.location, tv2.location);
});

test("selectDevice and addDevice clear their own busyAction before resuming pending cast (R2)", async () => {
  const tv1 = makeDevice("Living Room TV", "http://tv1/desc.xml");
  const tv2 = makeDevice("Bedroom TV", "http://tv2/desc.xml");
  const tv3 = makeDevice("Manual TV", "http://tv3/desc.xml");

  let releaseCast;
  const makeDeferredCast = (busyKey) => async () => {
    h.set({ busyAction: busyKey });
    await new Promise((resolve) => {
      releaseCast = resolve;
    });
    h.set({ busyAction: null });
  };

  const h = createHarness({
    busyAction: null,
    scanning: false,
    tabSnapshot: { tabId: 42 },
    tabDeviceSelections: {},
    tabCastSessions: [],
    status: null,
    activeTab: "magnet",
    scanDevices: async () => {
      h.state.devices = [tv1, tv2];
      h.state.selectedDevice = null;
    },
  });

  const actions = createDeviceActions(h.set, h.get, {
    gatewayClient: {
      scanDevices: async () => ({ devices: [tv1, tv2], selected: null, connected: false }),
      selectDevice: async () => ({ selected: tv2, status: null }),
      listDevices: async () => ({ devices: [tv1, tv2], selected: tv2, connected: true }),
      addDevice: async () => ({ device: tv3, devices: [tv1, tv2, tv3], selected: tv3, connected: true }),
      removeDevice: async () => ({ devices: [], selected: null, connected: false, ok: true }),
      getCapabilities: async () => ({ device: null, summary: {}, sink_count: 0, sink: [], source: [] }),
      getConfig: async () => ({}),
      updateConfig: async () => ({}),
    },
    persistGatewayCache: () => {},
  });

  // Case 1: selectDevice resumes pending cast without clobbering resumed busyAction
  await ensureDeviceForCast(h.set, h.get, "Magnet Movie", makeDeferredCast("magnet_cast_1"));
  assert.deepEqual(h.state.pendingCast, { label: "Magnet Movie", phase: "selecting" });

  await actions.selectDevice(tv2.location);
  assert.equal(h.state.busyAction, "magnet_cast_1");
  assert.equal(h.state.pendingCast, null);
  releaseCast();
  await Promise.resolve();
  assert.equal(h.state.busyAction, null);

  // Case 2: addDevice resumes pending cast without clobbering resumed busyAction
  h.state.selectedDevice = null;
  await ensureDeviceForCast(h.set, h.get, "Magnet Movie 2", makeDeferredCast("magnet_cast_2"));
  assert.deepEqual(h.state.pendingCast, { label: "Magnet Movie 2", phase: "selecting" });

  const ok = await actions.addDevice("192.168.1.99");
  assert.equal(ok, true);
  assert.equal(h.state.busyAction, "magnet_cast_2");
  assert.equal(h.state.pendingCast, null);
  releaseCast();
  await Promise.resolve();
  assert.equal(h.state.busyAction, null);
});

test("manual scanDevices arriving during an in-flight silent scan runs a full manual scan with toast (R7)", async () => {
  const tv1 = makeDevice("Living Room TV", "http://tv1/desc.xml");
  const scanCalls = [];
  let releaseSilent;

  const h = createHarness({
    busyAction: null,
    scanning: false,
    tabSnapshot: { tabId: 7 },
    tabDeviceSelections: {},
    tabCastSessions: [],
    status: null,
    activeTab: "sniff",
  });

  const actions = createDeviceActions(h.set, h.get, {
    gatewayClient: {
      scanDevices: async (_timeout, opts) => {
        scanCalls.push(Boolean(opts?.auto));
        if (opts?.auto) {
          await new Promise((resolve) => {
            releaseSilent = resolve;
          });
          return { devices: [], selected: null, connected: false };
        }
        return { devices: [tv1], selected: tv1, connected: true };
      },
      selectDevice: async () => ({ selected: tv1, status: null }),
      listDevices: async () => ({ devices: [tv1], selected: tv1, connected: true }),
      addDevice: async () => ({ device: tv1, devices: [tv1], selected: tv1, connected: true }),
      removeDevice: async () => ({ devices: [], selected: null, connected: false, ok: true }),
      getCapabilities: async () => ({ device: null, summary: {}, sink_count: 0, sink: [], source: [] }),
      getConfig: async () => ({}),
      updateConfig: async () => ({}),
    },
    persistGatewayCache: () => {},
  });

  const silentPromise = actions.scanDevices({ silent: true });
  const manualPromise = actions.scanDevices();
  releaseSilent();
  await Promise.all([silentPromise, manualPromise]);

  assert.deepEqual(scanCalls, [true, false]);
  assert.equal(h.state.selectedDevice?.location, tv1.location);
  assert.ok(h.toasts.some((t) => t.tone === "success" && t.text.includes("发现 1 台")));
});
