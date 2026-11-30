import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Fields } from "../src/forms";
import { moduleName } from "../src/api";
import { volumeGainDb, VolumeControl } from "../src/volume-control";
import { translate } from "../src/translations";

test("volume maps to the requested gain curve, including zero and +33.40 dB at ten", () => {
  assert.equal(volumeGainDb(0), -Infinity);
  assert.equal(volumeGainDb(1), 0);
  assert.ok(Math.abs(volumeGainDb(2) - 10.0544) < 0.001);
  assert.ok(Math.abs(volumeGainDb(5) - 23.3456) < 0.001);
  assert.equal(volumeGainDb(10), 33.4);
});

test("volume has a slider, two-decimal exact input and independent gain display", () => {
  const html = renderToStaticMarkup(
    createElement(VolumeControl, { value: 1.25, change: () => {} }),
  );
  assert.match(html, /type="range"/);
  assert.equal([...html.matchAll(/min="0" max="10" step="0.01"/g)].length, 2);
  assert.match(html, /type="number"/);
  assert.match(html, /value="1.25"/);
  assert.match(html, /volumeActualGain/);
  const unity = renderToStaticMarkup(
    createElement(VolumeControl, { value: 1, change: () => {} }),
  );
  assert.match(unity, /value="1.00"/);
  assert.match(unity, /0\.00 dB/);
  const silent = renderToStaticMarkup(
    createElement(VolumeControl, { value: 0, change: () => {} }),
  );
  assert.match(silent, /−∞/);
  const full = renderToStaticMarkup(
    createElement(VolumeControl, { value: 10, change: () => {} }),
  );
  assert.match(full, /value="10.00"/);
  assert.match(full, /\+33\.40 dB/);
  const fields = renderToStaticMarkup(
    createElement(Fields, {
      schema: {
        properties: {
          volume: {
            type: "number",
            default: 1,
            format: "perceived_volume",
            minimum: 0,
            maximum: 5,
            apply_policy: "hot",
          },
        },
      },
      values: { volume: 1 },
      set: () => {},
      profiles: [],
      assets: [],
      disabled: true,
    }),
  );
  assert.match(fields, /fieldset[^>]*disabled/);
  assert.match(fields, /type="range"/);
  assert.equal([...fields.matchAll(/max="5"/g)].length, 2);
  assert.match(fields, /hot/);
});

test("native volume names and controls support Chinese, English and Japanese", () => {
  for (const [locale, name] of [
    ["zh-CN", "音量调节"],
    ["en", "Volume Control"],
    ["ja", "音量調整"],
  ]) {
    assert.equal(moduleName("core.volume", locale), name);
    for (const key of [
      "volumeMappingHint",
      "volumeLimiterHint",
      "volumeSmoothing",
      "volumeModuleDescription",
    ])
      assert.notEqual(translate(locale, key), key);
  }
  assert.equal(moduleName("org.obliviousmic.loudness", "zh-CN"), "音量均衡");
});
