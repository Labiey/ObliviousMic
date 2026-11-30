import { processingGraph } from "./fixtures/processing-graph";
import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  NodeVersionNotice,
  upgradeNodePreset,
  upgradeNodeVersion,
} from "../src/node-version";
import { type Module } from "../src/graph";

const module = {
  manifest: { module_id: "org.obliviousmic.loudness", module_version: "1.3.0" },
} as Module;

test("explicit node upgrade preserves wiring, position, preset and other nodes", () => {
  const graph = structuredClone(processingGraph);
  graph.nodes[1] = {
    ...graph.nodes[1],
    module_version: "1.1.2",
    preset_id: "shared",
    position: { x: 10, y: 20 },
  };
  const values = { threshold: 0.35, options: { gain: 1 } };
  const next = upgradeNodeVersion(graph, "loudness", module, values);
  assert.equal(next.nodes[1].module_version, "1.3.0");
  assert.equal(graph.nodes[1].module_version, "1.1.2");
  assert.equal(next.nodes[1].preset_id, "shared");
  assert.deepEqual(next.nodes[1].position, graph.nodes[1].position);
  assert.equal(next.edges, graph.edges);
  assert.equal(next.nodes[0], graph.nodes[0]);
  values.options.gain = 9;
  assert.deepEqual(next.nodes[1].settings?.options, { gain: 1 });
  assert.throws(() => upgradeNodeVersion(graph, "source", module, {}));
});

test("outdated nodes have an explicit upgrade notice, current nodes do not", () => {
  const props = { module, busy: false, upgrade: () => {} };
  const node = { ...processingGraph.nodes[1], module_version: "1.1.2" };
  const html = renderToStaticMarkup(
    createElement(NodeVersionNotice, { ...props, node }),
  );
  assert.match(html, /role="status"/);
  assert.match(html, /nodeVersionMismatch/);
  assert.match(html, /upgradeNodeVersion/);
  assert.equal(
    renderToStaticMarkup(
      createElement(NodeVersionNotice, {
        ...props,
        node: { ...node, module_version: "1.3.0" },
      }),
    ),
    "",
  );
});

test("node upgrade posts the old revision for migration instead of GET against the new schema", async () => {
  const calls: { path: string; payload: any; method: string | undefined }[] =
    [];
  const originalFetch = globalThis.fetch;
  const upgraded = {
    preset_id: "new-table",
    module_id: module.manifest.module_id,
    module_version: "1.3.0",
    name: "Azure · v1.3.0",
    revision: 1,
    compatible: true,
    settings: { pitch: 1.35 },
  };
  globalThis.fetch = async (path, init) => {
    calls.push({
      path: String(path),
      payload: init?.body ? JSON.parse(String(init.body)) : null,
      method: init?.method,
    });
    return new Response(JSON.stringify(upgraded), { status: 200 });
  };
  try {
    const graph = structuredClone(processingGraph);
    const node = {
      ...graph.nodes[1],
      module_version: "1.1.1",
      preset_id: "old-table",
    };
    graph.nodes[1] = node;
    const record = {
      ...upgraded,
      preset_id: "old-table",
      revision: 7,
      compatible: false,
    };
    const result = await upgradeNodePreset(node, module, record, {
      ...record,
      settings: { pitch: 1.75 },
    });
    assert.deepEqual(calls, [
      {
        path: `/api/v1/modules/${node.type}/presets/old-table/upgrade`,
        method: "POST",
        payload: {
          expected_revision: 7,
          version: "1.3.0",
          settings: { pitch: 1.75 },
        },
      },
    ]);
    const next = upgradeNodeVersion(
      graph,
      node.id,
      module,
      result.settings!,
      result.preset_id,
    );
    assert.equal(next.nodes[1].module_version, "1.3.0");
    assert.equal(next.nodes[1].preset_id, "new-table");
    assert.deepEqual(next.nodes[1].settings, { pitch: 1.35 });
    assert.equal(graph.nodes[1].preset_id, "old-table");
    assert.equal(next.edges, graph.edges);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("an unloadable old table still upgrades using a revision summary, and failures propagate", async () => {
  const originalFetch = globalThis.fetch;
  const paths: string[] = [];
  const node = { ...processingGraph.nodes[1], preset_id: "old-table" };
  globalThis.fetch = async (path) => {
    paths.push(String(path));
    if (String(path).endsWith("/presets"))
      return new Response(
        JSON.stringify({
          presets: [
            {
              preset_id: "old-table",
              module_id: node.type,
              revision: 3,
            },
          ],
        }),
      );
    return new Response(
      JSON.stringify({ error: "preset_upgrade_incompatible" }),
      { status: 400 },
    );
  };
  try {
    await assert.rejects(
      () => upgradeNodePreset(node, module),
      /preset_upgrade_incompatible/,
    );
    assert.deepEqual(paths, [
      "/api/v1/presets",
      `/api/v1/modules/${node.type}/presets/old-table/upgrade`,
    ]);
    assert.equal(node.preset_id, "old-table");
  } finally {
    globalThis.fetch = originalFetch;
  }
});
