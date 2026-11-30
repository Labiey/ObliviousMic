import { processingGraph } from "./fixtures/processing-graph";
import test from "node:test";
import assert from "node:assert/strict";
import {
  connectionError,
  defaults,
  hotChange,
  type Module,
  ports,
  endpointOptions,
} from "../src/graph.ts";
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
test("typed edges reject duplicate producers, wrong types and cycles", () => {
  const graph = structuredClone(processingGraph);
  assert.match(
    connectionError(graph, modules, "loudness.decision", "sink.audio")!,
    /类型/,
  );
  assert.match(
    connectionError(graph, modules, "source.audio", "sink.audio")!,
    /生产者.*Merge/,
  );
  graph.edges = [];
  assert.equal(
    connectionError(graph, modules, "source.audio", "loudness.audio"),
    null,
  );
  graph.edges = [{ from: "source.audio", to: "loudness.audio" }];
  assert.equal(
    connectionError(graph, modules, "source.audio", "sink.audio"),
    null,
  );
  graph.edges = [{ from: "loudness.audio", to: "sink.audio" }];
  assert.match(
    connectionError(graph, modules, "loudness.audio", "loudness.audio")!,
    /环/,
  );
  assert.match(
    connectionError(graph, modules, "source.bad", "loudness.audio")!,
    /端口/,
  );
});
test("schema defaults and hot projection omit reprepare/unknown fields", () => {
  const schema = {
    properties: {
      gain: { default: 0, apply_policy: "hot" },
      model: { default: "a", apply_policy: "reprepare" },
      enabled: { default: false, apply_policy: "hot" },
    },
  };
  assert.deepEqual(defaults(schema), { gain: 0, model: "a", enabled: false });
  assert.deepEqual(
    hotChange(schema, { gain: 3, model: "b", enabled: true, unknown: 1 }),
    { gain: 3, enabled: true },
  );
});

test("host endpoint ports support typed text and multiple independently named audio routes", () => {
  for (const role of endpointOptions) {
    const node = { id: "endpoint", type: role.type };
    assert.deepEqual(ports(node, [], role.direction), [
      role.port === "text"
        ? {
            id: "text",
            kind: "metadata",
            metadata_schema: "org.obliviousmic.text.v1",
            schema_version: 1,
          }
        : { id: role.port, kind: role.kind },
    ]);
    assert.deepEqual(
      ports(node, [], role.direction === "inputs" ? "outputs" : "inputs"),
      [],
    );
  }
  const graph = {
    ...processingGraph,
    nodes: [
      { id: "text", type: "core.text_source" },
      { id: "captions", type: "core.text_sink" },
      { id: "metadata", type: "core.metadata_source" },
      { id: "mic", type: "core.capture" },
      { id: "file", type: "core.file_source" },
      { id: "speaker", type: "core.device_sink" },
      { id: "record", type: "core.file_sink" },
    ],
    edges: [],
  };
  assert.equal(connectionError(graph, [], "text.text", "captions.text"), null);
  assert.match(
    connectionError(graph, [], "metadata.metadata", "captions.text")!,
    /协议/,
  );
  assert.equal(connectionError(graph, [], "mic.audio", "speaker.audio"), null);
  assert.equal(connectionError(graph, [], "file.audio", "record.audio"), null);
  assert.match(
    connectionError(graph, [], "text.text", "speaker.audio")!,
    /类型/,
  );
});
