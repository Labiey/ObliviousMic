import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { RuntimeMonitor } from "../src/home";
import type { Module } from "../src/graph";
import {
  confidenceValue,
  IdentityMonitorView,
  type IdentityTelemetry,
} from "../src/identity-monitor";

const data: IdentityTelemetry = {
  state: "running",
  revision: 7,
  epoch: 2,
  nodes: [
    {
      id: "cam",
      module_id: "org.obliviousmic.campplus",
      observation: { score: 0.72, age_seconds: 0.1, mixture_energy_db: -24 },
      gate: {
        confidence: 0.63,
        age_seconds: 0.1,
        open_threshold: 0.55,
        close_threshold: 0.35,
        opened: true,
        reason: "open",
      },
    },
    {
      id: "gate",
      module_id: "core.gate",
      gate: {
        opened: true,
        confidence: 0.63,
        age_seconds: 0.1,
        open_threshold: 0.55,
        close_threshold: 0.35,
        reason: "open",
      },
    },
  ],
  edges: [{ from: "cam", to: "gate" }],
};
const render = (value: IdentityTelemetry | null) =>
  renderToStaticMarkup(createElement(IdentityMonitorView, { data: value }));

test("recoverable cloud request failure is visible without replacing graph status", () => {
  const html = renderToStaticMarkup(
    createElement(RuntimeMonitor, {
      modules: [],
      metrics: {
        runtime: {
          state: "running",
          nodes: [
            {
              id: "tts_1",
              request_status: {
                error_code: "tts_provider_http_429",
                failures: 1,
                successes: 2,
              },
            },
          ],
        },
        devices: {},
        resources: {},
      } as any,
    }),
  );
  assert.match(html, /tts_1/);
  assert.match(html, /cloudRequestSkipped/);
  assert.match(html, /ttsRateLimited/);
  assert.doesNotMatch(html, /graph_changed_or_failed/);
});

test("Gate buffering is distinguished from a failed identity decision", () => {
  const html = render({
    ...data,
    nodes: data.nodes.map((n) =>
      n.id === "gate"
        ? {
            ...n,
            gate: {
              opened: false,
              reason: "onset_buffering",
              onset_protection_ms: 200,
              waiting_frames: 1600,
              age_seconds: 0.1,
            },
          }
        : n,
    ),
  });
  assert.match(html, /identityOnsetBuffering/);
  assert.match(html, /identityOnsetBuffer/);
  assert.doesNotMatch(html, /identityGateOpen/);
});
test("homepage shows confidence monitoring only when CAM++ is installed", () => {
  assert.doesNotMatch(
    renderToStaticMarkup(
      createElement(RuntimeMonitor, { metrics: null, modules: [] }),
    ),
    /identityConfidence/,
  );
  const modules = [
    { manifest: { module_id: "org.obliviousmic.campplus" } },
  ] as Module[];
  assert.match(
    renderToStaticMarkup(
      createElement(RuntimeMonitor, { metrics: null, modules }),
    ),
    /identityConfidence/,
  );
});
test("confidence stays in CAM telemetry while Gate reports the actual audio switch", () => {
  const html = render(data);
  assert.match(html, /0\.720/);
  assert.match(html, /0\.630/);
  assert.match(html, /0\.550/);
  assert.match(html, /0\.350/);
  assert.match(html, /identityGateOpen/);
  assert.equal((html.match(/role="meter"/g) || []).length, 1);
  const unconnected = render({ ...data, edges: [] });
  assert.match(unconnected, /identityNoGate/);
  assert.match(unconnected, /0\.630/);
  assert.match(unconnected, /identityDecisionTrue/);
});
test("stopped, missing or stale signals never keep old confidence or an open indicator", () => {
  for (const value of [null, { ...data, state: "stopped" }]) {
    const html = render(value);
    assert.doesNotMatch(html, /0\.720|0\.630|identityGateOpen/);
  }
  const staleGate = render({
    ...data,
    nodes: data.nodes.map((n) => ({
      ...n,
      gate: { ...n.gate, age_seconds: n.id === "cam" ? 2 : 0.1 },
    })),
  });
  assert.match(staleGate, /0\.720/);
  assert.doesNotMatch(staleGate, /0\.630/);
  // With watchdog=0 the actual Gate can remain open even if CAM telemetry is stale.
  assert.match(staleGate, /identityGateOpen/);
  const expired = render({
    ...data,
    nodes: data.nodes.map((n) =>
      n.id === "gate"
        ? {
            ...n,
            gate: {
              opened: false,
              age_seconds: 0.1,
              reason: "control_timeout",
            },
          }
        : n,
    ),
  });
  assert.match(expired, /identityControlTimeout/);
  assert.doesNotMatch(expired, /identityGateOpen/);
  for (const value of [NaN, Infinity, 2, -2, "0.5", undefined])
    assert.equal(confidenceValue(value), null);
  assert.equal(confidenceValue(-0.2), -0.2);
});
