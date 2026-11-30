import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { linkedPresetEdits, synchronizePreset } from "../src/linked-parameters";
import { ModuleSettings } from "../src/module-settings";
import type { Graph, Module } from "../src/graph";
import type { ParameterPreset } from "../src/parameter-presets";

const preset: ParameterPreset = {
  preset_id: "shared",
  module_id: "example.level",
  module_version: "1.0.0",
  revision: 1,
  name: "Calls",
  compatible: true,
  settings: { gain: 3, options: { values: [1, 2] } },
  secret_fields: ["api_key"],
};
const graph: Graph = {
  graph_schema: 1,
  graph_id: "main",
  revision: 1,
  edges: [],
  nodes: [
    {
      id: "one",
      type: "example.level",
      preset_id: "shared",
      settings: { gain: 1, api_key: "one" },
    },
    {
      id: "two",
      type: "example.level",
      preset_id: "shared",
      settings: { gain: 2, api_key: "two" },
    },
    { id: "independent", type: "example.level", settings: { gain: 9 } },
  ],
};

test("module settings reuse the linked preset editor and common save actions", () => {
  const module = {
    manifest: { module_id: "example.level", module_version: "1.0.0" },
    actions: [],
    settings_schema: {
      properties: { gain: { type: "number", default: 0, apply_policy: "hot" } },
    },
  } as unknown as Module;
  const noop = () => {};
  const html = renderToStaticMarkup(
    createElement(ModuleSettings, {
      module,
      assets: [],
      binding: {
        id: preset.preset_id,
        record: preset,
        link: noop,
        remember: noop,
      },
      edit: noop,
      save: async () => {},
      run: async () => {},
      hot: async () => {},
      node: true,
    }),
  );
  assert.match(html, /value="shared" selected=""/);
  assert.match(html, /Calls/);
  assert.match(html, /value="3"/);
  assert.match(html, /saveSettings/);
  assert.match(html, /saveAndUpdateHot/);
  assert.match(html, /livePresetSwitchHint/);
  assert.doesNotMatch(html, /saveDefaults|saveDraft/);
  assert.doesNotMatch(html, /nodeInstance|unlinkedParameters|saveAs/);
  assert.doesNotMatch(html, /newParameterTableName|class="inline-form"/);
  assert.match(html, /aria-label="newParameterTable"/);
  assert.match(html, /aria-label="renameParameterTableTitle"/);
  assert.equal((html.match(/parameter-table-editor/g) || []).length, 1);
  assert.match(html, /disabled=""[^>]*title="lastParameterTable"/);
  assert.equal(graph.nodes[0].preset_id, "shared");
  assert.equal(preset.settings?.gain, 3);
});

test("parameter tables are authoritative for all linked nodes, including credentials", () => {
  const table = {
    ...preset,
    table_schema: 2,
    settings: { gain: 8, api_key: "test-only" },
  };
  const result = synchronizePreset(graph, table);
  assert.deepEqual(result.nodes[0].settings, table.settings);
  assert.deepEqual(result.nodes[1].settings, table.settings);
  assert.deepEqual(result.nodes[2].settings, { gain: 9 });
  assert.equal(graph.nodes[0].settings?.gain, 1);
});

test("saving a graph includes only current table references after switching presets", () => {
  const selected = { ...preset, preset_id: "selected" };
  const unrelated = { ...preset, module_id: "core.delay", preset_id: "delay" };
  const drafts = {
    [preset.preset_id]: preset,
    [selected.preset_id]: selected,
    [unrelated.preset_id]: unrelated,
  };
  assert.deepEqual(linkedPresetEdits(graph, drafts), [preset]);

  const switched = {
    ...graph,
    nodes: graph.nodes.map((node) =>
      node.preset_id === preset.preset_id
        ? { ...node, preset_id: selected.preset_id }
        : node,
    ),
  };
  assert.deepEqual(linkedPresetEdits(switched, drafts), [selected]);
  assert.equal(drafts[preset.preset_id], preset);
});

test("safe mode blocks live changes while ordinary table saving remains available", () => {
  const module = {
    manifest: { module_id: "example.level", module_version: "1.0.0" },
    actions: [],
    settings_schema: {
      properties: { gain: { type: "number", default: 0, apply_policy: "hot" } },
    },
  } as unknown as Module;
  const html = renderToStaticMarkup(
    createElement(ModuleSettings, {
      module,
      assets: [],
      binding: {
        id: preset.preset_id,
        record: preset,
        link: () => {},
        remember: () => {},
      },
      edit: () => {},
      save: async () => {},
      run: async () => {},
      hot: async () => {},
      hotBlockReason: "liveParametersInactive",
    }),
  );
  assert.match(
    html,
    /disabled="" title="liveParametersInactive"[^>]*>saveAndUpdateHot</,
  );
  assert.match(html, /<button>saveSettings<\/button>/);
});
