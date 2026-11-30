import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { AudioDeviceOptions } from "../src/audio-device-options";

const devices = [
  {
    id: 4,
    name: "Shared mic",
    host_api: "MME",
    input_channels: 1,
    output_channels: 0,
  },
  {
    id: 12,
    name: "Shared mic",
    host_api: "Windows WASAPI",
    default_sample_rate: 48000,
    input_channels: 1,
    output_channels: 0,
  },
  {
    id: 21,
    name: "Speaker",
    host_api: "Windows WASAPI",
    default_sample_rate: 44100,
    input_channels: 0,
    output_channels: 2,
  },
  {
    id: 25,
    name: "Other output",
    host_api: "Windows DirectSound",
    input_channels: 0,
    output_channels: 2,
  },
];

test("offline stable identity stays selected rather than displaying the first device", () => {
  const selected = "audio:" + "a".repeat(64);
  const html = renderToStaticMarkup(
    createElement(AudioDeviceOptions, {
      devices: [
        {
          id: "audio:" + "b".repeat(64),
          index: 0,
          name: "new headset",
          host_api: "Windows WASAPI",
          output_channels: 2,
        },
      ],
      direction: "output",
      selected,
    }),
  );
  assert.ok(html.includes(`value="${selected}" disabled=""`));
  assert.ok(html.includes("audioDeviceUnavailable"));
});

test("ambiguous devices cannot be selected", () => {
  const html = renderToStaticMarkup(
    createElement(AudioDeviceOptions, {
      devices: [
        {
          id: "audio:" + "a".repeat(64),
          index: 0,
          name: "duplicate",
          host_api: "Windows WASAPI",
          output_channels: 2,
          selectable: false,
        },
      ],
      direction: "output",
    }),
  );
  assert.match(html, /disabled=""/);
  assert.ok(html.includes("deviceAmbiguous"));
});

test("both device directions default to WASAPI and preserve real device IDs", () => {
  const input = renderToStaticMarkup(
    createElement(AudioDeviceOptions, { devices, direction: "input" }),
  );
  assert.match(input, /value="12"/);
  assert.match(input, /Shared mic · 48 kHz · Windows WASAPI/);
  assert.doesNotMatch(input, /MME|Speaker|value="4"/);
  const output = renderToStaticMarkup(
    createElement(AudioDeviceOptions, { devices, direction: "output" }),
  );
  assert.match(output, /value="21"/);
  assert.match(output, /Speaker · 44.1 kHz · Windows WASAPI/);
  assert.doesNotMatch(output, /DirectSound|Shared mic/);
});

test("full list includes other APIs, and hiding it retains a saved non-WASAPI value", () => {
  const all = renderToStaticMarkup(
    createElement(AudioDeviceOptions, {
      devices,
      direction: "output",
      showAll: true,
    }),
  );
  assert.match(all, /Windows WASAPI/);
  assert.match(all, /Windows DirectSound/);
  assert.doesNotMatch(all, /Shared mic/);
  const retained = renderToStaticMarkup(
    createElement(AudioDeviceOptions, {
      devices,
      direction: "input",
      selected: 4,
    }),
  );
  assert.match(retained, /<option hidden="" value="4">/);
  assert.match(retained, /value="12"/);
  assert.doesNotMatch(retained, /value="25"/);
  assert.equal(devices[0].id, 4);
  assert.doesNotMatch(all + retained, /NaN|undefined|0 kHz/);
});
