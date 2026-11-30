import type { Graph } from "./graph";

export function withoutModule(graph: Graph, moduleId: string): Graph {
  const removed = new Set(
    graph.nodes.filter((n) => n.type === moduleId).map((n) => n.id),
  );
  return {
    ...graph,
    nodes: graph.nodes.filter((n) => !removed.has(n.id)),
    edges: graph.edges.filter(
      (e) =>
        !removed.has(e.from.split(".")[0]) && !removed.has(e.to.split(".")[0]),
    ),
  };
}

export type ModuleRemovalPreview = {
  confirmation: string;
  versions: string[];
  graphs: {
    profile_id: string | null;
    name: string;
    nodes: number;
    main_invalidated: boolean;
  }[];
  retained_shared_assets: number;
};
