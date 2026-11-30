import test from "node:test";
import assert from "node:assert/strict";
import { ports, type Graph, type Module } from "../src/graph.ts";
import { reconcileNodes, visibleInputs } from "../src/graph-view.ts";

const modules = [
  {
    manifest: {
      module_id: "core.merge",
      module_version: "1.0.0",
      ports: {
        inputs: Array.from({ length: 8 }, (_, i) => ({
          id: `in${i + 1}`,
          kind: "audio",
          optional: i > 1,
        })),
        outputs: [{ id: "audio", kind: "audio" }],
      },
    },
  },
] as Module[];

function graph(inputs: number[]): Graph {
  return {
    graph_schema: 1,
    graph_id: "merge_ports",
    revision: 1,
    nodes: [
      { id: "source", type: "core.capture" },
      { id: "merge", type: "core.merge", settings: { in8_gain: 0.25 } },
      { id: "sink", type: "core.device_sink" },
    ],
    edges: [
      ...inputs.map((input) => ({
        from: "source.audio",
        to: `merge.in${input}`,
      })),
      { from: "merge.audio", to: "sink.audio" },
    ],
  };
}

test("Merge shows connected inputs plus one spare, capped at the declared maximum", () => {
  for (let count = 0; count <= 8; count++) {
    const g = graph(Array.from({ length: count }, (_, i) => i + 1));
    const visible = visibleInputs(g.nodes[1], g, modules);
    assert.deepEqual(
      visible.map((port) => port.id),
      Array.from({ length: Math.min(count + 1, 8) }, (_, i) => `in${i + 1}`),
    );
    // Visibility never removes declared ports from graph validation.
    assert.equal(ports(g.nodes[1], modules, "inputs").length, 8);
    assert.equal(
      visible.filter((port) => port.spare).length,
      count < 8 ? 1 : 0,
    );
  }
});

test("disconnect and undo preserve sparse port IDs, edges and per-input gain", () => {
  const before = graph([1, 2, 8]);
  const after = structuredClone(before);
  after.edges = after.edges.filter((edge) => edge.to !== "merge.in2");
  assert.deepEqual(
    visibleInputs(after.nodes[1], after, modules).map((port) => port.id),
    ["in1", "in8", "in2"],
  );
  assert.ok(visibleInputs(after.nodes[1], after, modules).at(-1)?.spare);
  assert.deepEqual(after.nodes[1].settings, { in8_gain: 0.25 });
  assert.ok(after.edges.some((edge) => edge.to === "merge.in8"));
  assert.deepEqual(
    visibleInputs(before.nodes[1], before, modules).map((port) => port.id),
    ["in1", "in2", "in8", "in3"],
  );
  assert.deepEqual(visibleInputs(after.nodes[2], after, modules), [
    { id: "audio", kind: "audio" },
  ]);
});

test("port changes refresh Merge data while preserving position, selection and other nodes", () => {
  const initial = graph([]);
  const current = reconcileNodes([], initial, modules, "merge");
  current[1].measured = { width: 220, height: 138 };
  const next = reconcileNodes(current, graph([1, 2]), modules, "merge");
  assert.equal(next[0], current[0]);
  assert.equal(next[2], current[2]);
  assert.notEqual(next[1].data, current[1].data);
  const [first, second, third] = modules[0].manifest.ports.inputs;
  assert.deepEqual(next[1].data.inputs, [
    first,
    second,
    { ...third, spare: true },
  ]);
  assert.equal(next[1].selected, true);
  assert.deepEqual(next[1].position, current[1].position);
  assert.equal(reconcileNodes(next, graph([1, 2]), modules, "merge"), next);
});
