import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { DeviceLevels, levelPercent, levelText } from "../src/device-levels";

test("dBFS scale treats silence as empty and clamps clipping without NaN widths", () => {
  assert.equal(levelPercent(null), 0);
  assert.equal(levelPercent(-30), 50);
  assert.equal(levelPercent(-90), 0);
  assert.equal(levelPercent(3), 100);
  assert.equal(levelPercent(NaN), 0);
  assert.equal(levelText(null), "−∞");
  assert.equal(levelText(-6.0206), "-6.0");
});

test("stopped monitor labels the selected devices and channels without starting capture", () => {
  const html = renderToStaticMarkup(
    createElement(DeviceLevels, {
      devices: [
        { id: 3, name: "Selected mic" },
        { id: 4, name: "Selected output" },
      ],
      routes: {
        input_device: 3,
        output_device: 4,
        sample_rate: 48000,
        output_sample_rate: 48000,
        channels: 1,
        output_channels: 2,
      },
    }),
  );
  assert.match(html, /Selected mic/);
  assert.match(html, /Selected output/);
  assert.equal((html.match(/role="meter"/g) || []).length, 3);
  assert.doesNotMatch(html, /NaN/);
});
