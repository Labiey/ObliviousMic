import test from "node:test";
import assert from "node:assert/strict";
import { reconcileNodes, graphWithPositions } from "../src/graph-view.ts";
import { seed, type Graph, type Module } from "../src/graph.ts";
import { GraphHistory } from "../src/history.ts";
import { latestModuleVersions } from "../src/catalog-state.ts";

test("only older node versions are marked and catalog refresh does not edit the graph", () => {
  const moduleId = "test.gain";
  const modules: Module[] = [
    {
      manifest: {
        module_id: moduleId,
        module_version: "1.2.0",
        ports: { inputs: [], outputs: [] },
        processing: {},
      },
      actions: [],
      settings_schema: {},
      missing_dependencies: [],
    },
  ];
  const graph: Graph = {
    ...seed,
    nodes: [
      { id: "older", type: moduleId, module_version: "1.9.0" },
      { id: "latest", type: moduleId, module_version: "1.10.0" },
      { id: "newer", type: moduleId, module_version: "1.11.0" },
      { id: "active", type: moduleId },
      { id: "unknown", type: moduleId, module_version: "unknown" },
      { id: "sink", type: "core.device_sink" },
    ],
    edges: [],
  };
  const packages = [{ module_id: moduleId, version: "1.10.0", active: false }];
  const versions = (compatible: boolean) =>
    latestModuleVersions(modules, packages, [
      { module_id: moduleId, version: "1.11.0", compatible },
    ]);
  const local = reconcileNodes(
    [],
    graph,
    modules,
    null,
    false,
    false,
    null,
    versions(false),
  );
  assert.deepEqual(
    local.map((node) => node.data.upgradeVersion),
    ["1.10.0", undefined, undefined, "1.10.0", undefined, undefined],
  );
  const published = reconcileNodes(
    local,
    graph,
    modules,
    null,
    false,
    false,
    null,
    versions(true),
  );
  assert.deepEqual(
    published.map((node) => node.data.upgradeVersion),
    ["1.11.0", "1.11.0", undefined, "1.11.0", undefined, undefined],
  );
  assert.equal(graphWithPositions(graph, published), graph);
});

test("graph refresh preserves node dimensions, dragging and unchanged identities", () => {
  const graph = structuredClone(seed);
  const nodes = reconcileNodes([], graph, [], "device_sink_1");
  nodes[1].measured = { width: 220, height: 138 };
  nodes[1].dragging = true;
  nodes[1].position = { x: 420, y: 190 };
  assert.equal(
    reconcileNodes(nodes, graph, [], "device_sink_1", false, true),
    nodes,
  );
  const updated = graphWithPositions(graph, nodes);
  const refreshed = reconcileNodes(nodes, updated, [], "device_sink_1");
  assert.equal(refreshed, nodes);
  const undone = reconcileNodes(nodes, graph, [], "device_sink_1");
  assert.deepEqual(undone[1].position, { x: 325, y: 150 });
  assert.equal(undone[1].measured, nodes[1].measured);
  assert.equal(undone[0], nodes[0]);
});

test("adding consecutive modules selects only the latest and keeps deliberate multiselection", () => {
  const graph = structuredClone(seed);
  let nodes = reconcileNodes([], graph, [], "device_sink_1");
  for (const id of ["delay", "delay_2", "delay_3"]) {
    graph.nodes.push({ id, type: "core.delay" });
    nodes = reconcileNodes(nodes, graph, [], id);
    assert.deepEqual(
      nodes.filter((node) => node.selected).map((node) => node.id),
      [id],
    );
  }
  nodes[0].selected = true;
  assert.equal(reconcileNodes(nodes, graph, [], "capture_1"), nodes);
  const cleared = reconcileNodes(nodes, graph, [], null, true);
  assert.equal(
    cleared.some((node) => node.selected),
    false,
  );
});

test("a completed multiframe drag records one undo step and restores every moved node", () => {
  const history = new GraphHistory(seed);
  const before = structuredClone(history.present);
  const nodes = reconcileNodes([], before, [], "device_sink_1");
  nodes[1].position = { x: 410, y: 180 };
  nodes[1].position = { x: 480, y: 210 };
  nodes[0].position = { x: 120, y: 210 };
  history.update(graphWithPositions(history.present, nodes), false);
  history.commitPreview(before);
  assert.equal(history.undo(), true);
  assert.deepEqual(history.present, before);
  assert.equal(history.undo(), false);
  assert.equal(history.redo(), true);
  assert.deepEqual(history.present.nodes[1].position, { x: 480, y: 210 });
  assert.deepEqual(history.present.nodes[0].position, { x: 120, y: 210 });
});

test("canvas-only positions and selection never turn a port click into a graph edit", () => {
  const graph = structuredClone(seed);
  for (const node of graph.nodes) delete node.position;
  const history = new GraphHistory(graph);
  const nodes = reconcileNodes([], graph, [], "capture_1");
  nodes[0].selected = true;
  nodes[0].measured = { width: 220, height: 140 };
  const next = graphWithPositions(graph, nodes);
  assert.equal(next, graph);
  assert.equal(history.update(next, false), false);
  assert.equal(history.canUndo, false);
  nodes[0].position = { x: 70, y: 180 };
  const moved = graphWithPositions(graph, nodes);
  assert.deepEqual(moved.nodes[0].position, { x: 70, y: 180 });
  assert.equal(moved.nodes[1].position, undefined);
  assert.equal(moved.nodes[1], graph.nodes[1]);
});
