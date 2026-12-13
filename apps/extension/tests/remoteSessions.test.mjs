import test from "node:test";
import assert from "node:assert/strict";

import {
  activateTabCastSession,
  applyPolledDeviceStatus,
  buildRemotePayloadForTab,
  createEmptyRemoteSessionsState,
  listActiveSessionSummaries,
  removeTabCastSession,
  setTabSessionUi,
} from "../src/lib/remoteSessions.ts";

function makeStatus(deviceLocation, deviceName, title, state = "PLAYING") {
  return {
    connected: true,
    device: {
      udn: `uuid:${deviceName}`,
      name: deviceName,
      model_name: "TV",
      manufacturer: "Brand",
      location: deviceLocation,
      ip: "192.168.1.10",
      has_av_transport: true,
      has_rendering_control: true,
      preferred: false,
    },
    transport_state: state,
    position: 10,
    duration: 300,
    volume: 30,
    muted: false,
    media: {
      url: `http://192.168.1.2:8000/${title}.mp4`,
      title,
      source_type: "direct",
    },
    lan_ip: "192.168.1.2",
    base_url: "http://192.168.1.2:8000",
    error: null,
  };
}

test("floating remote only appears on the casting tab, never on other tabs", () => {
  const statusA = makeStatus("http://tv1/desc.xml", "LivingRoom", "MovieA");
  const { nextState, invalidatedTabIds } = activateTabCastSession(
    createEmptyRemoteSessionsState(),
    { tabId: 10, status: statusA, now: 1000 }
  );

  assert.deepEqual(invalidatedTabIds, []);

  const payloadTabA = buildRemotePayloadForTab(nextState, 10, 1500);
  assert.equal(payloadTabA.visible, true);
  assert.equal(payloadTabA.expanded, true);
  assert.equal(payloadTabA.isOriginTab, true);
  assert.equal(payloadTabA.status?.media.title, "MovieA");

  const payloadTabB = buildRemotePayloadForTab(nextState, 20, 1500);
  assert.equal(payloadTabB.visible, false);
  assert.equal(payloadTabB.expanded, false);
  assert.equal(payloadTabB.isOriginTab, false);
  assert.equal(payloadTabB.status, null);
});

test("multi-device: different tabs can cast to different devices concurrently", () => {
  const statusA = makeStatus("http://tv1/desc.xml", "LivingRoom", "MovieA");
  const statusB = makeStatus("http://tv2/desc.xml", "Bedroom", "MovieB");

  const step1 = activateTabCastSession(createEmptyRemoteSessionsState(), {
    tabId: 10,
    status: statusA,
    now: 1000,
  });
  const step2 = activateTabCastSession(step1.nextState, {
    tabId: 20,
    status: statusB,
    now: 2000,
  });

  assert.deepEqual(step2.invalidatedTabIds, []);
  assert.equal(listActiveSessionSummaries(step2.nextState, 2500).length, 2);

  const pA = buildRemotePayloadForTab(step2.nextState, 10, 2500);
  const pB = buildRemotePayloadForTab(step2.nextState, 20, 2500);
  const pC = buildRemotePayloadForTab(step2.nextState, 30, 2500);

  assert.equal(pA.visible, true);
  assert.equal(pA.status?.media.title, "MovieA");
  assert.equal(pB.visible, true);
  assert.equal(pB.status?.media.title, "MovieB");
  assert.equal(pC.visible, false);

  // Stopping Tab 20 does not affect Tab 10
  const afterStopB = removeTabCastSession(step2.nextState, 20);
  assert.equal(buildRemotePayloadForTab(afterStopB, 10, 3000).visible, true);
  assert.equal(buildRemotePayloadForTab(afterStopB, 20, 3000).visible, false);
});

test("single/shared device: casting from another tab invalidates the previous tab's cast session", () => {
  const statusA = makeStatus("http://tv1/desc.xml", "LivingRoom", "MovieA");
  const statusB = makeStatus("http://tv1/desc.xml", "LivingRoom", "MovieB");

  const step1 = activateTabCastSession(createEmptyRemoteSessionsState(), {
    tabId: 10,
    status: statusA,
    now: 1000,
  });
  const step2 = activateTabCastSession(step1.nextState, {
    tabId: 20,
    status: statusB,
    now: 2000,
  });

  assert.deepEqual(step2.invalidatedTabIds, [10]);

  const pA = buildRemotePayloadForTab(step2.nextState, 10, 2500);
  const pB = buildRemotePayloadForTab(step2.nextState, 20, 2500);
  assert.equal(pA.visible, false);
  assert.equal(pA.status, null);
  assert.equal(pB.visible, true);
  assert.equal(pB.status?.media.title, "MovieB");
});

test("per-tab UI toggle and polled TV stop lifecycle stay isolated per device", () => {
  const statusA = makeStatus("http://tv1/desc.xml", "LivingRoom", "MovieA");
  const statusB = makeStatus("http://tv2/desc.xml", "Bedroom", "MovieB");

  let state = activateTabCastSession(createEmptyRemoteSessionsState(), {
    tabId: 10,
    status: statusA,
    now: 1000,
  }).nextState;
  state = activateTabCastSession(state, {
    tabId: 20,
    status: statusB,
    now: 1000,
  }).nextState;

  state = setTabSessionUi(state, 10, { expanded: false });
  assert.equal(buildRemotePayloadForTab(state, 10, 2000).expanded, false);
  assert.equal(buildRemotePayloadForTab(state, 20, 2000).expanded, true);

  // TV 1 stops after grace period -> Tab 10 ends, Tab 20 stays active
  const stoppedA = makeStatus("http://tv1/desc.xml", "LivingRoom", "MovieA", "STOPPED");
  const polled = applyPolledDeviceStatus(
    state,
    "http://tv1/desc.xml",
    stoppedA,
    20_000
  );
  assert.deepEqual(polled.endedTabIds, [10]);
  assert.equal(buildRemotePayloadForTab(polled.nextState, 10, 20_000).visible, false);
  assert.equal(buildRemotePayloadForTab(polled.nextState, 20, 20_000).visible, true);
});
