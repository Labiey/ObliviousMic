import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Home } from "../src/home";
import { deviceErrorKey } from "../src/device-errors";
import type { Metrics } from "../src/types";

function renderHome(named: boolean) {
  const metrics: Metrics = {
    active_revision: 1,
    last_known_good_revision: 1,
    epoch: 1,
    runtime: {},
    resources: {},
    devices: { state: "stopped" },
    transactions: [],
    requires_named_device_controls: named,
  };
  return renderToStaticMarkup(
    createElement(Home, {
      workspace: null,
      profiles: [],
      devices: [],
      system: null,
      metrics,
      routes: {
        input_device: 38,
        output_device: 34,
        sample_rate: 48000,
        output_sample_rate: 44100,
        channels: 1,
        output_channels: 1,
      },
      setRoutes: () => {},
      switchProfile: () => {},
      createProfile: () => {},
      saveRoutes: () => {},
      device: () => {},
      saveConfig: () => {},
      dirty: false,
      busy: false,
      endpointControls: createElement(
        "button",
        { "data-host": "endpoints" },
        "Start endpoints",
      ),
    }),
  );
}

test("home replaces legacy routing with endpoint controls for an applied named graph", () => {
  const html = renderHome(true);
  assert.match(html, /data-host="endpoints"/);
  assert.doesNotMatch(html, /aria-label="inputDevice"|saveRoutes/);
  assert.match(html, /systemInfo/);
});

test("home keeps legacy controls for compatible graphs and translates the old error", () => {
  const html = renderHome(false);
  assert.match(html, /aria-label="inputDevice"/);
  assert.match(html, /saveRoutes/);
  assert.doesNotMatch(html, /data-host="endpoints"/);
  assert.equal(
    deviceErrorKey("Error: use named endpoint device controls for this graph"),
    "useNamedDeviceControls",
  );
});
