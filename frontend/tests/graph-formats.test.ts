import test from "node:test";
import assert from "node:assert/strict";
import {
  formatGraph,
  sampleRateLabel,
  resamplingLabel,
  type GraphFormats,
} from "../src/graph-formats.ts";
import { reconcileNodes } from "../src/graph-view.ts";
import { seed } from "../src/graph.ts";

test("formats show fractional kHz accurately and label only converted edges", () => {
  assert.equal(sampleRateLabel(44100), "44.1 kHz");
  assert.equal(sampleRateLabel(48000), "48 kHz");
  assert.equal(sampleRateLabel(192000), "192 kHz");
  const formats: GraphFormats = {
    scope: "applied",
    nodes: {},
    edges: [
      {
        from: "capture.audio",
        to: "asr.audio",
        input_rate: 48000,
        output_rate: 16000,
        resampling: true,
      },
      {
        from: "capture.audio",
        to: "gate.audio",
        input_rate: 48000,
        output_rate: 48000,
        resampling: false,
      },
    ],
  };
  assert.equal(
    resamplingLabel(formats, "capture.audio", "asr.audio"),
    "48 kHz → 16 kHz",
  );
  assert.equal(
    resamplingLabel(formats, "capture.audio", "gate.audio"),
    undefined,
  );
  assert.equal(resamplingLabel(null, "capture.audio", "asr.audio"), undefined);
});

test("moving nodes preserves format request identity, while rewiring changes it", () => {
  const moved = structuredClone(seed);
  moved.revision++;
  moved.nodes[0].position = { x: 234, y: 432 };
  assert.deepEqual(formatGraph(moved), formatGraph(seed));
  moved.edges = [];
  assert.notDeepEqual(formatGraph(moved), formatGraph(seed));
});

test("negotiated ports survive selection/layout refresh and clear when report is stale", () => {
  const formats: GraphFormats = {
    scope: "preview",
    nodes: {
      capture_1: {
        inputs: {},
        outputs: { audio: { sample_rate: 48000, channels: 1 } },
      },
      device_sink_1: {
        inputs: { audio: { sample_rate: 44100, channels: 1 } },
        outputs: {},
      },
    },
    edges: [],
  };
  const nodes = reconcileNodes([], seed, [], null, false, false, formats);
  assert.deepEqual(nodes[0].data.audioFormats, formats.nodes.capture_1);
  assert.equal(
    reconcileNodes(nodes, seed, [], null, false, false, formats),
    nodes,
  );
  const cleared = reconcileNodes(nodes, seed, [], null, false, false, null);
  assert.equal(cleared[0].data.audioFormats, undefined);
});
