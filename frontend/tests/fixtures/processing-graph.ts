import { seed, type Graph } from "../../src/graph";

// Tests of module editing need an explicit processing node; the application
// seed intentionally contains only device endpoints.
export const processingGraph: Graph = {
  ...seed,
  nodes: [
    { id: "source", type: "core.capture" },
    {
      id: "loudness",
      type: "org.obliviousmic.loudness",
      settings: { target_lufs: -18 },
    },
    { id: "sink", type: "core.device_sink" },
  ],
  edges: [
    { from: "source.audio", to: "loudness.audio" },
    { from: "loudness.audio", to: "sink.audio" },
  ],
};
