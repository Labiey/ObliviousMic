import { useEffect, useState } from "react";
import { api } from "./api";
import { formatGraph, type GraphFormats } from "./graph-formats";
import type { Graph } from "./graph";
import type { Routes } from "./types";

export function useGraphFormats(
  graph: Graph,
  routes: Routes,
  preferApplied: boolean,
  revision: string,
) {
  const key = JSON.stringify([
    formatGraph(graph),
    routes,
    preferApplied,
    revision,
  ]);
  const [result, setResult] = useState<{
    key: string;
    formats: GraphFormats | null;
  } | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      const [graph, routes, prefer_applied] = JSON.parse(key);
      try {
        const formats = await api(
          `graphs/${encodeURIComponent(graph.graph_id)}/formats`,
          "POST",
          {
            graph,
            routes,
            prefer_applied,
          },
          controller.signal,
        );
        if (!controller.signal.aborted) setResult({ key, formats });
      } catch {
        if (!controller.signal.aborted) setResult({ key, formats: null });
      }
    }, 350);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [key]);
  return result?.key === key ? result.formats : null;
}
