import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  AudioDeviceRefresh,
  deviceRefreshBlocked,
  parseDeviceSelection,
} from "../src/audio-device-refresh";
import { AudioDeviceOptions } from "../src/audio-device-options";
import { EndpointDevices } from "../src/endpoint-devices";
import type { Metrics } from "../src/types";

const metrics: Metrics = {
  active_revision: 0,
  last_known_good_revision: 0,
  epoch: 0,
  devices: { state: "stopped" },
  endpoint_devices: { state: "stopped" },
  runtime: {},
  resources: {},
  transactions: [],
};

test("device selection keeps the stored string and represents system default as null", () => {
  const id = "audio:" + "a".repeat(64);
  assert.equal(parseDeviceSelection(id), id);
  assert.equal(parseDeviceSelection(""), null);
  assert.equal(parseDeviceSelection("unselected"), "unselected");
});

test("refresh has an explicit idle-only button and a reason while either audio host runs", () => {
  const action = async () => {};
  const ready = renderToStaticMarkup(
    createElement(AudioDeviceRefresh, { disabled: false, refresh: action }),
  );
  assert.ok(ready.includes("refreshAudioDevices"));
  assert.ok(!ready.includes("disabled="));
  const running = renderToStaticMarkup(
    createElement(AudioDeviceRefresh, { disabled: true, refresh: action }),
  );
  assert.ok(running.includes("disabled="));
  assert.ok(running.includes("refreshAudioDevicesStopHint"));
  assert.equal(deviceRefreshBlocked(metrics), false);
  assert.equal(
    deviceRefreshBlocked({
      ...metrics,
      endpoint_devices: { state: "running" },
    }),
    true,
  );
  assert.equal(
    deviceRefreshBlocked({ ...metrics, devices: { state: "starting" } }),
    true,
  );
  assert.equal(
    deviceRefreshBlocked(metrics, [
      { state: "queued", kind: "device_start" } as any,
    ]),
    true,
  );
  const endpoint = renderToStaticMarkup(
    createElement(EndpointDevices, {
      metrics,
      submit: action,
      execute: async (fn) => fn(),
    }),
  );
  assert.ok(endpoint.includes("refreshAudioDevices"));
});

test("an unavailable selection is shown as a disabled choice", () => {
  const html = renderToStaticMarkup(
    createElement(AudioDeviceOptions, {
      devices: [
        {
          id: "audio:" + "b".repeat(64),
          name: "Unrelated new device",
          output_channels: 2,
          host_api: "WASAPI",
        },
      ],
      direction: "output",
      selected: "unselected",
    }),
  );
  assert.match(html, /value="unselected" disabled=""/);
  assert.ok(html.includes("audioDeviceUnavailable"));
});
