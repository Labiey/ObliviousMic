import type { Graph } from "./graph";

export type AudioPortFormat = { sample_rate: number; channels: number };
export type GraphFormats = {
  scope: "applied" | "preview";
  nodes: Record<
    string,
    {
      inputs: Record<string, AudioPortFormat>;
      outputs: Record<string, AudioPortFormat>;
    }
  >;
  edges: {
    from: string;
    to: string;
    input_rate: number;
    output_rate: number;
    resampling: boolean;
  }[];
};

export function sampleRateLabel(rate: number): string {
  return `${Number((rate / 1000).toFixed(3))} kHz`;
}

// Canvas positions/revisions never change formats or trigger a new request.
export function formatGraph(graph: Graph): Graph {
  return {
    ...graph,
    revision: 1,
    nodes: graph.nodes.map(({ position, ...node }) => node),
  };
}

export function resamplingLabel(
  formats: GraphFormats | null,
  from: string,
  to: string,
) {
  const edge = formats?.edges.find(
    (edge) => edge.from === from && edge.to === to,
  );
  return edge?.resampling
    ? `${sampleRateLabel(edge.input_rate)} → ${sampleRateLabel(edge.output_rate)}`
    : undefined;
}
