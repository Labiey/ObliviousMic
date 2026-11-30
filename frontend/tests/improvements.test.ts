import { processingGraph } from "./fixtures/processing-graph";
import test from "node:test";
import assert from "node:assert/strict";
import { GraphHistory } from "../src/history.ts";
import { type Module } from "../src/graph.ts";
import {
  nearestPort,
  connectionPair,
  freshNodeId,
  type Endpoint,
} from "../src/ports.ts";
const modules = [
  {
    manifest: {
      module_id: "org.obliviousmic.loudness",
      ports: {
        inputs: [{ id: "audio", kind: "audio" }],
        outputs: [
          { id: "audio", kind: "audio" },
          { id: "decision", kind: "metadata" },
        ],
      },
    },
  },
] as Module[];
const endpoint = (
  node: string,
  port: string,
  direction: "input" | "output",
): Endpoint => ({ node, port, direction });
test("bounded undo keeps only the requested history and redo branches are discarded", () => {
  const history = new GraphHistory(processingGraph, 2);
  for (let revision = 2; revision <= 4; revision++)
    history.update({ ...history.present, revision });
  assert.equal(history.undo(), true);
  assert.equal(history.present.revision, 3);
  assert.equal(history.undo(), true);
  assert.equal(history.present.revision, 2);
  assert.equal(history.undo(), false);
  assert.equal(history.redo(), true);
  history.update({ ...history.present, revision: 9 });
  assert.equal(history.canRedo, false);
  history.setLimit(1);
  assert.equal(history.undo(), true);
  assert.equal(history.undo(), false);
});
test("drag previews form one undo entry, reset isolates profiles, and snapshots do not alias", () => {
  const history = new GraphHistory(processingGraph);
  const before = structuredClone(history.present);
  for (let x = 1; x < 4; x++) {
    const draft = structuredClone(history.present);
    draft.nodes[0].position = { x, y: 0 };
    history.update(draft, false);
    draft.nodes[0].position.x = 900;
  }
  assert.equal(history.canUndo, false);
  assert.equal(history.present.nodes[0].position?.x, 3);
  history.commitPreview(before);
  assert.equal(history.undo(), true);
  assert.deepEqual(history.present, before);
  assert.equal(history.undo(), false);
  history.reset(processingGraph);
  assert.equal(history.canRedo, false);
});
test("two-click wiring normalizes input-first connections and never snaps to an incompatible closer port", () => {
  const graph = structuredClone(processingGraph);
  graph.edges = [];
  const input = endpoint("sink", "audio", "input");
  const output = endpoint("loudness", "audio", "output");
  const wrong = endpoint("loudness", "decision", "output");
  assert.deepEqual(connectionPair(input, output), {
    from: "loudness.audio",
    to: "sink.audio",
  });
  assert.equal(connectionPair(input, input), null);
  const locations = [
    { endpoint: wrong, x: 0, y: 0 },
    { endpoint: output, x: 12, y: 0 },
  ];
  assert.equal(
    nearestPort(0, 0, locations, input, graph, modules)?.endpoint,
    output,
  );
  assert.equal(nearestPort(0, 0, [locations[0]], input, graph, modules), null);
  assert.equal(nearestPort(50, 0, locations, input, graph, modules), null);
  graph.edges = [{ from: "source.audio", to: "sink.audio" }];
  assert.equal(nearestPort(0, 0, locations, input, graph, modules), null);
});
test("snap rejects cycles and node IDs are unique after removal and re-addition", () => {
  const graph = structuredClone(processingGraph);
  graph.nodes.push(
    { ...graph.nodes[1], id: "loudness_1" },
    { ...graph.nodes[1], id: "loudness_3" },
  );
  assert.equal(freshNodeId("org.obliviousmic.loudness", graph), "loudness_2");
  const input = endpoint("loudness", "audio", "input"),
    output = endpoint("loudness", "audio", "output");
  assert.equal(
    nearestPort(
      0,
      0,
      [{ endpoint: output, x: 0, y: 0 }],
      input,
      graph,
      modules,
    ),
    null,
  );
});
