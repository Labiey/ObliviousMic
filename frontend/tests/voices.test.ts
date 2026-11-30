import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { withVoice } from "../src/voice-selection";
import { ModuleSettings } from "../src/module-settings";
import type { Module, Graph } from "../src/graph";

test("changing identity clears stale private overrides while preserving node parameters", () => {
  const before = {
    profile_id: "one",
    model_asset: "core-one",
    model_path: "old.onnx",
    threshold: 0.7,
  };
  assert.deepEqual(withVoice(before, "two"), {
    profile_id: "two",
    model_asset: "",
    model_path: "",
    threshold: 0.7,
  });
  assert.equal(before.model_asset, "core-one");
});

test("module settings edit a parameter table without a node or global identity selector", () => {
  const module = {
    manifest: { module_id: "example.voice", module_version: "1.0.0" },
    settings_schema: {
      properties: {
        profile_id: { type: "string", format: "profile_id", default: "" },
        threshold: { type: "number", default: 0.5 },
      },
    },
    actions: [],
  } as unknown as Module;
  const graph: Graph = {
    graph_schema: 1,
    graph_id: "g",
    revision: 1,
    edges: [],
    nodes: [
      {
        id: "one",
        type: "example.voice",
        settings: { profile_id: "alice", threshold: 0.7 },
      },
      {
        id: "two",
        type: "example.voice",
        settings: { profile_id: "bob", threshold: 0.3 },
      },
    ],
  };
  const html = renderToStaticMarkup(
    createElement(ModuleSettings, {
      module,
      assets: [],
      binding: {
        id: "table",
        record: {
          preset_id: "table",
          module_id: "example.voice",
          module_version: "1.0.0",
          name: "Bob",
          revision: 1,
          compatible: true,
          settings: { profile_id: "bob", threshold: 0.3 },
        },
        link: () => {},
        remember: () => {},
      },
      edit: () => {},
      save: async () => {},
      run: async () => {},
    }),
  );
  assert.doesNotMatch(html, /instance|节点实例/);
  assert.match(html, /Bob/);
  assert.match(html, /value="0.3"/);
  assert.doesNotMatch(html, /value="workspace"/);
  assert.doesNotMatch(html, /value="alice"|value="bob"/);
  assert.equal(graph.nodes[0].settings?.threshold, 0.7);
});
