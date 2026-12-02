import assert from "node:assert/strict";
import test from "node:test";
import { GraphHistory } from "../src/history";
import type { Graph } from "../src/graph";
import {
  channelChanges,
  channelFromNode,
  chooseWorkbenchPreset,
  hasUnsavedWorkbenchChanges,
  rebaseGraphParameters,
  visibleHotSchema,
  type LiveNode,
} from "../src/workbench-parameters";

test("only edited fields applicable to the chosen provider are submitted", () => {
  const node: LiveNode = {
    id: "voice_1",
    module_id: "test.voice",
    module_version: "1.0.0",
    group: "speech",
    parameter_revision: 3,
    pending: false,
    settings_schema: {
      properties: {
        provider: { type: "string" },
        voice: { type: "string", visible_when: { provider: ["a"] } },
        key: {
          type: "string",
          secret: true,
          visible_when: { provider: ["b"] },
        },
      },
    },
    settings: { provider: "a", voice: "default" },
    saved_settings: { provider: "a", voice: "default" },
    save_target: { kind: "graph" },
    temporary: [],
  };
  const channel = channelFromNode(node);
  assert.deepEqual(Object.keys(visibleHotSchema(channel).properties), [
    "provider",
    "voice",
  ]);
  channel.values = { provider: "b", voice: "alt", key: "example-key" };
  channel.edited = new Set(["provider", "voice", "key"]);
  assert.deepEqual(channelChanges(channel, channel.applied), {
    provider: "b",
    key: "example-key",
  });
  channel.applied = { ...channel.values };
  assert.deepEqual(channelChanges(channel, channel.applied), {});
  assert.deepEqual(channelChanges(channel, channel.saved), {
    provider: "b",
    key: "example-key",
  });
  const selected = chooseWorkbenchPreset(channel, {
    preset_id: "other",
    name: "Saved provider",
    revision: 1,
    compatible: true,
    switchable: true,
    settings: { provider: "a", voice: "other voice" },
  });
  assert.equal(selected.presetPending, true);
  assert.deepEqual(selected.values, { provider: "a", voice: "other voice" });
  assert.deepEqual(channelChanges(selected, selected.preset!.settings), {});
});

test("workbench differences follow the saved values and table, even after runtime apply", () => {
  const node: LiveNode = {
    id: "tts",
    module_id: "org.obliviousmic.tts",
    module_version: "1.5.0",
    group: "speech",
    parameter_revision: 1,
    pending: false,
    settings_schema: {
      properties: {
        rate: { type: "number" },
        key: { type: "string", secret: true },
      },
    },
    settings: { rate: 1 },
    saved_settings: { rate: 1 },
    save_target: null,
    unsaved_secrets: [],
    temporary: [],
    preset_selection: {
      options: [],
      running_id: "one",
      saved_id: "one",
      temporary: null,
    },
  };
  const channel = channelFromNode(node);
  assert.equal(hasUnsavedWorkbenchChanges(channel), false);
  channel.values.rate = 1.5;
  assert.equal(hasUnsavedWorkbenchChanges(channel), true);
  channel.applied.rate = 1.5;
  assert.equal(hasUnsavedWorkbenchChanges(channel), true);
  channel.saved = { rate: 1.5 };
  assert.equal(hasUnsavedWorkbenchChanges(channel), false);

  const secretOnly = channelFromNode({ ...node, unsaved_secrets: ["key"] });
  assert.equal(hasUnsavedWorkbenchChanges(secretOnly), true);
  assert.equal(secretOnly.values.key, undefined);

  const selected = chooseWorkbenchPreset(channel, {
    preset_id: "two",
    name: "Another table with the same visible values",
    revision: 1,
    compatible: true,
    switchable: true,
    settings: { rate: 1.5 },
  });
  assert.equal(hasUnsavedWorkbenchChanges(selected), true);
});

test("saving workbench fields keeps other graph drafts and undo history", () => {
  const base: Graph = {
    graph_schema: 1,
    graph_id: "test",
    revision: 1,
    nodes: [
      {
        id: "node",
        type: "core.volume",
        preset_id: "one",
        settings: { volume: 1, smoothing_ms: 20 },
      },
      {
        id: "other",
        type: "core.volume",
        preset_id: "two",
        settings: { volume: 1 },
      },
    ],
    edges: [],
  };
  const draft = structuredClone(base);
  draft.nodes[0].settings!.smoothing_ms = 55;
  draft.nodes[1].settings!.volume = 0.3;
  const history = new GraphHistory(base);
  history.update(draft);
  const saved = structuredClone(base);
  saved.nodes[0].settings!.volume = 2;
  history.rebase((graph) => rebaseGraphParameters(graph, base, saved));

  assert.deepEqual(history.present.nodes[0].settings, {
    volume: 2,
    smoothing_ms: 55,
  });
  assert.equal(history.present.nodes[1].settings!.volume, 0.3);
  assert.equal(history.undo(), true);
  assert.deepEqual(history.present.nodes[0].settings, {
    volume: 2,
    smoothing_ms: 20,
  });
  assert.equal(history.present.nodes[1].settings!.volume, 1);
});

test("saving a table selection rebases the link while preserving canvas edits", () => {
  const graph: Graph = {
    graph_schema: 1,
    graph_id: "test",
    revision: 1,
    nodes: [{ id: "tts", type: "org.obliviousmic.tts", preset_id: "azure" }],
    edges: [],
  };
  const local = structuredClone(graph);
  local.nodes[0].position = { x: 11, y: 29 };
  const saved = structuredClone(graph);
  saved.nodes[0].preset_id = "qwen";
  saved.nodes[0].settings = { provider: "qwen" };
  assert.deepEqual(rebaseGraphParameters(local, graph, saved).nodes[0], {
    ...saved.nodes[0],
    position: local.nodes[0].position,
  });
  local.nodes[0].preset_id = "another";
  assert.deepEqual(rebaseGraphParameters(local, graph, saved), local);
});
