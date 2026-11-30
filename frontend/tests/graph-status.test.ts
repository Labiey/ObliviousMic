import { processingGraph } from "./fixtures/processing-graph";
import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  GraphState,
  previewStateKey,
  mainStateKey,
  hasUnsavedGraphChanges,
  hasProcessingGraphChanges,
} from "../src/graph-status";
import { RuntimeMonitor } from "../src/home";
import type { GraphStatus, Metrics } from "../src/types";

const applied: GraphStatus = {
  workspace_profile_id: null,
  configuration_revision: 5,
  state: "applied",
};
const metrics = {
  active_revision: 24,
  last_known_good_revision: 24,
  epoch: 2,
  runtime: { state: "running" },
  devices: { state: "stopped" },
  transactions: [],
  resources: {},
} as Metrics;

test("saved linked table values are not unsaved graph edits, but draft tables and positions are", () => {
  const saved = structuredClone(processingGraph);
  saved.nodes[1].preset_id = "shared";
  const edited = structuredClone(saved);
  edited.nodes[1].settings = { target_lufs: -24 };
  const routes = {
    input_device: null,
    output_device: null,
    sample_rate: 16000,
    output_sample_rate: 16000,
    channels: 1,
    output_channels: 1,
  };
  assert.equal(
    hasUnsavedGraphChanges(edited, saved, routes, routes, false),
    false,
  );
  assert.equal(
    hasUnsavedGraphChanges(edited, saved, routes, routes, true),
    true,
  );
  edited.nodes[1].position = { x: 10, y: 20 };
  assert.equal(
    hasUnsavedGraphChanges(edited, saved, routes, routes, false),
    true,
  );
  assert.equal(
    hasUnsavedGraphChanges(
      saved,
      saved,
      { ...routes, output_device: 9 },
      routes,
      false,
    ),
    true,
  );
});

test("preview distinguishes local edits, saved changes and successful promotion", () => {
  assert.equal(previewStateKey(applied, true, false), "previewEditing");
  assert.equal(previewStateKey(applied, false, true), "previewApplying");
  assert.equal(previewStateKey(null, false, false), "previewChecking");
  assert.equal(
    previewStateKey({ ...applied, state: "saved_not_applied" }, false, false),
    "previewSaved",
  );
  assert.equal(previewStateKey(applied, false, false), "previewMatchesMain");
  assert.equal(
    previewStateKey(applied, true, false, true),
    "previewLayoutEditing",
  );
});

test("layout and internal tokens can be saved without changing processing; edits to the route or parameters cannot", () => {
  const saved = structuredClone(processingGraph);
  const moved = structuredClone(saved);
  const routes = {
    input_device: null,
    output_device: null,
    sample_rate: 16000,
    output_sample_rate: 16000,
    channels: 1,
    output_channels: 1,
  };
  moved.nodes[1].position = { x: 300, y: 400 };
  moved.revision += 1;
  const before = structuredClone(moved);
  assert.equal(
    hasUnsavedGraphChanges(moved, saved, routes, routes, false),
    true,
  );
  assert.equal(
    hasProcessingGraphChanges(moved, saved, routes, routes, false),
    false,
  );
  assert.deepEqual(moved, before);
  assert.equal(
    hasProcessingGraphChanges(moved, saved, routes, routes, true),
    true,
  );
  assert.equal(
    hasProcessingGraphChanges(
      moved,
      saved,
      { ...routes, sample_rate: 48000 },
      routes,
      false,
    ),
    true,
  );
  const disconnected = structuredClone(moved);
  disconnected.edges.pop();
  assert.equal(
    hasProcessingGraphChanges(disconnected, saved, routes, routes, false),
    true,
  );
  const edited = structuredClone(moved);
  edited.nodes[1].settings = { target_lufs: -24 };
  assert.equal(
    hasProcessingGraphChanges(edited, saved, routes, routes, false),
    true,
  );
  edited.nodes[1].preset_id = "another-table";
  assert.equal(
    hasProcessingGraphChanges(edited, saved, routes, routes, false),
    true,
  );
});

test("layout-only preview explicitly describes unsaved layout while main stays applied", () => {
  const html = renderToStaticMarkup(
    createElement(GraphState, {
      status: applied,
      dirty: true,
      layoutOnly: true,
      applying: false,
      metrics,
    }),
  );
  assert.match(html, /preview · previewLayoutEditing/);
  assert.match(html, /saveLayoutHint/);
  assert.match(html, /main · mainApplied/);
});
test("main and preview labels hide concurrency counters, including on Home", () => {
  const html = renderToStaticMarkup(
    createElement(GraphState, {
      status: applied,
      dirty: false,
      applying: false,
      metrics,
    }),
  );
  assert.match(html, /preview · previewMatchesMain/);
  assert.match(html, /main · mainApplied/);
  assert.doesNotMatch(html, /R24|R5|Epoch/);
  const home = renderToStaticMarkup(createElement(RuntimeMonitor, { metrics }));
  assert.match(home, /graphMainState/);
  assert.match(home, /mainApplied/);
  assert.doesNotMatch(home, /R24|graphRevision/);
  assert.equal(
    mainStateKey({ ...metrics, runtime: { state: "safe" } }),
    "safe",
  );
});

test("normal device stop keeps main applied while Home shows stopped instead of safety mute", () => {
  const idle = {
    ...metrics,
    runtime: { state: "idle", failure_policy: "mute" },
  };
  assert.equal(mainStateKey(idle), "mainApplied");
  const home = renderToStaticMarkup(
    createElement(RuntimeMonitor, { metrics: idle }),
  );
  assert.match(home, />stopped</);
  assert.match(home, /mainApplied/);
  assert.doesNotMatch(home, />safe</);
  const graph = renderToStaticMarkup(
    createElement(GraphState, {
      status: applied,
      dirty: false,
      applying: false,
      metrics: idle,
    }),
  );
  assert.match(graph, /previewMatchesMain/);
  assert.match(graph, /mainApplied/);
});
