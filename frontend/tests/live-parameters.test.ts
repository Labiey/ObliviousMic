import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  liveParameterBlockReason,
  LiveParameterButton,
} from "../src/live-parameters";
import { Fields } from "../src/forms";
import { hotChange } from "../src/graph";
import type { Metrics } from "../src/types";

const active = {
  runtime: { state: "running", nodes: [{ id: "loudness_1" }] },
  transactions: [],
} as unknown as Metrics;

test("live updates require a known active instance and wait for graph switching", () => {
  assert.equal(
    liveParameterBlockReason(
      { ...active, runtime: { state: "idle" } },
      "loudness_1",
    ),
    "liveParametersStopped",
  );
  assert.equal(
    liveParameterBlockReason(null, "loudness_1"),
    "liveParametersUnknown",
  );
  assert.equal(
    liveParameterBlockReason(
      { ...active, runtime: { state: "safe" } },
      "loudness_1",
    ),
    "liveParametersInactive",
  );
  assert.equal(
    liveParameterBlockReason(active, "loudness_2"),
    "liveParametersNotApplied",
  );
  assert.equal(
    liveParameterBlockReason(
      { ...active, transactions: [{ state: "VERIFYING" }] },
      "loudness_1",
    ),
    "liveParametersSwitching",
  );
  assert.equal(liveParameterBlockReason(active, "loudness_1"), null);
  const render = (metrics: Metrics) =>
    renderToStaticMarkup(
      createElement(LiveParameterButton, {
        metrics,
        nodeId: "loudness_1",
        update: () => {},
      }),
    );
  assert.match(
    render({ ...active, runtime: { state: "safe" } }),
    /disabled=""/,
  );
  assert.match(
    render({ ...active, runtime: { state: "safe" } }),
    /liveParametersInactive/,
  );
  assert.doesNotMatch(render(active), /disabled/);
});

test("gain fields show both units and apply policy, and max gain never enters hot payload", () => {
  const schema = {
    properties: {
      max_gain_db: {
        type: "number",
        unit: "dB",
        apply_policy: "reprepare",
        default: 12,
      },
      target_lufs: {
        type: "number",
        unit: "LUFS",
        apply_policy: "hot",
        default: -18,
      },
    },
  };
  const values = { max_gain_db: 6, target_lufs: -24 };
  const html = renderToStaticMarkup(
    createElement(Fields, {
      schema,
      values,
      set: () => {},
      profiles: [],
      assets: [],
    }),
  );
  assert.match(html, /dB · reprepare/);
  assert.match(html, /LUFS · hot/);
  assert.deepEqual(hotChange(schema, values), { target_lufs: -24 });
  assert.equal(values.max_gain_db, 6);
});
