import test from "node:test";
import assert from "node:assert/strict";
import { reconcileEndpointBindings } from "../src/endpoint-bindings";

test("the panel uses remembered routes and defaults an unbound device endpoint", () => {
  const endpoints = {
    inputs: { mic: { kind: "audio" } },
    outputs: { speaker: { kind: "audio" } },
  };
  assert.deepEqual(
    reconcileEndpointBindings(
      endpoints,
      {},
      { inputs: { mic: 38 }, outputs: { speaker: 34 } },
    ),
    { inputs: { mic: 38 }, outputs: { speaker: 34 } },
  );
  assert.deepEqual(
    reconcileEndpointBindings(
      endpoints,
      {},
      { inputs: { mic: null }, outputs: {} },
    ),
    { inputs: { mic: null }, outputs: { speaker: null } },
  );
});

test("topology changes discard stale device roles and skip files", () => {
  const endpoints = {
    inputs: {
      clip: { kind: "audio" },
      text: { kind: "metadata" },
      next: { kind: "audio" },
    },
    outputs: { speaker: { kind: "audio" } },
  };
  const saved = {
    inputs: { next: 2, mic: 38 },
    outputs: { speaker: 3, old: 34 },
  };
  assert.deepEqual(
    reconcileEndpointBindings(endpoints, { clip: "core.file_source" }, saved),
    { inputs: { next: 2 }, outputs: { speaker: 3 } },
  );
});
