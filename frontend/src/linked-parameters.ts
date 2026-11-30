import type { Graph } from "./graph";
import { presetValues, type ParameterPreset } from "./parameter-presets";

export function synchronizePreset(graph: Graph, preset: ParameterPreset) {
  const next = structuredClone(graph);
  for (const node of next.nodes) {
    if (node.type === preset.module_id && node.preset_id === preset.preset_id)
      node.settings = presetValues(preset);
  }
  return next;
}

export function linkedPresetEdits(
  graph: Graph,
  drafts: Record<string, ParameterPreset>,
) {
  const linked = new Set<ParameterPreset>();
  for (const node of graph.nodes) {
    if (!node.preset_id) continue;
    const draft = drafts[node.preset_id];
    if (draft?.module_id === node.type) linked.add(draft);
  }
  return [...linked];
}
