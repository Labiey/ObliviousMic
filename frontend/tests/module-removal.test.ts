import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { withoutModule } from "../src/module-removal";
import { InstalledModuleCard } from "../src/installed-module-card";
import { GraphHistory } from "../src/history";
import { translate } from "../src/translations";
import type { Graph, Module } from "../src/graph";

const id = "example.gain";
const graph: Graph = {
  graph_schema: 1,
  graph_id: "test",
  nodes: [
    { id: "capture", type: "core.capture" },
    { id: "gain", type: id, module_version: "1.0.0", preset_id: "old" },
    { id: "gain2", type: id },
    {
      id: "other",
      type: "core.volume",
      settings: { volume: 1.23 },
      position: { x: 50, y: 100 },
    },
    { id: "sink", type: "core.device_sink" },
  ],
  edges: [
    { from: "capture.audio", to: "gain.audio" },
    { from: "gain.audio", to: "other.audio" },
    { from: "gain2.audio", to: "sink.audio" },
    { from: "other.audio", to: "sink.audio" },
  ],
};
const module: Module = {
  manifest: {
    module_id: id,
    module_version: "2.0.0",
    ports: { inputs: [], outputs: [] },
    processing: {},
  },
  settings_schema: {},
  actions: [],
  missing_dependencies: [],
};

test("deletion removes all instances and incident wires without reconnecting or losing unrelated edits", () => {
  const original = structuredClone(graph);
  const clean = withoutModule(graph, id);
  assert.deepEqual(
    clean.nodes.map((n) => n.id),
    ["capture", "other", "sink"],
  );
  assert.deepEqual(clean.edges, [{ from: "other.audio", to: "sink.audio" }]);
  assert.deepEqual(clean.nodes[1], original.nodes[3]);
  assert.deepEqual(graph, original);
  const history = new GraphHistory(graph);
  history.update({ ...graph, edges: [] });
  history.reset(clean);
  assert.equal(history.undo(), false); // Deleted tables and nodes cannot reappear through Undo.
});

function card(packages: Record<string, unknown>[], current = graph) {
  return renderToStaticMarkup(
    createElement(InstalledModuleCard, {
      module,
      graph: current,
      packages,
      busy: false,
      add() {},
      openSettings() {},
      reset() {},
      remove() {},
      activate() {},
      uninstall() {},
    }),
  );
}

test("whole-module deletion remains available for referenced modules, while only-version uninstall is disabled", () => {
  const html = card([{ module_id: id, version: "2.0.0", active: true }]);
  assert.match(html, /title="removeModuleHint"[^>]*>/);
  assert.doesNotMatch(html, /disabled=""[^>]*title="removeModuleHint"/);
  assert.match(html, /disabled=""[^>]*title="moduleLastVersionHint"/);
  assert.ok(html.includes("uninstallModuleVersion"));
});

test("version removal distinguishes references to the concrete version", () => {
  const html = card(
    [
      { module_id: id, version: "1.0.0", active: false },
      { module_id: id, version: "2.0.0", active: true },
    ],
    { ...graph, nodes: graph.nodes.filter((n) => n.id !== "gain2") },
  );
  assert.match(html, /disabled=""[^>]*title="moduleReferenced"/);
  assert.match(html, /class="text danger" title="uninstallModuleVersionHint"/);
});

test("destructive removal warnings and version retention are translated in every language", () => {
  for (const language of ["zh-CN", "en", "ja"]) {
    for (const key of [
      "uninstallModuleVersion",
      "moduleLastVersionHint",
      "moduleRemovalCurrentGraph",
      "moduleRemovalDataWarning",
      "moduleRemovalContinue",
      "moduleRemovalChanged",
      "moduleRemovalCleanupPending",
    ]) {
      assert.notEqual(translate(language, key), key);
    }
  }
});
