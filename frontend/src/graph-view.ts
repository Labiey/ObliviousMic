import type { Node } from "@xyflow/react";
import {
  endpointRole,
  ports,
  type Graph,
  type GraphNode,
  type Module,
  type Port,
} from "./graph";
import type { GraphFormats } from "./graph-formats";
import { compareVersions, isModuleVersion } from "./catalog-state";
import { moduleLabel, moduleName } from "./catalog-presentation";
import { translate } from "./translations";

export type VisibleInput = Port & { spare?: boolean };

export function visibleInputs(
  node: GraphNode,
  graph: Graph,
  modules: Module[],
): VisibleInput[] {
  const inputs = ports(node, modules, "inputs");
  if (node.type !== "core.merge") return inputs;
  const connected = new Set(graph.edges.map((edge) => edge.to));
  const isConnected = (port: Port) => connected.has(`${node.id}.${port.id}`);
  const active = inputs.filter(isConnected);
  const spare = inputs.find((port) => !isConnected(port));
  return spare ? [...active, { ...spare, spare: true }] : active;
}

// Keep React Flow's measurements and transient state when the saved graph changes.
export function reconcileNodes(
  current: Node[],
  graph: Graph,
  modules: Module[],
  selected: string | null,
  selectOnly = false,
  dragging = false,
  formats: GraphFormats | null = null,
  latestVersions?: ReadonlyMap<string, string>,
  language = "zh-CN",
): Node[] {
  const existing = new Map(current.map((node) => [node.id, node]));
  const added = graph.nodes.some((node) => !existing.has(node.id));
  const next = graph.nodes.map((node, index): Node => {
    const old = existing.get(node.id);
    const position =
      dragging && old
        ? old.position
        : node.position || { x: 45 + index * 280, y: 150 };
    const module = modules.find(
      (module) => module.manifest.module_id === node.type,
    );
    const endpoint = endpointRole(node.type);
    const version = node.module_version || module?.manifest.module_version;
    const latest = latestVersions?.get(node.type);
    const data = {
      label: endpoint
        ? translate(language, endpoint.label)
        : module
          ? moduleLabel(module, language)
          : moduleName(
              node.type,
              language,
              undefined,
              translate(language, "nodeModuleUnavailable"),
            ),
      type: node.type,
      version,
      upgradeVersion:
        latest &&
        isModuleVersion(version) &&
        compareVersions(version, latest) < 0
          ? latest
          : undefined,
      inputs: visibleInputs(node, graph, modules),
      outputs: ports(node, modules, "outputs"),
      audioFormats: formats?.nodes[node.id],
    };
    const isSelected =
      selectOnly || added
        ? node.id === selected
        : (old?.selected ?? node.id === selected);
    const sameData = old && JSON.stringify(old.data) === JSON.stringify(data);
    if (
      old &&
      sameData &&
      old.selected === isSelected &&
      old.position.x === position.x &&
      old.position.y === position.y
    )
      return old;
    return {
      ...old,
      id: node.id,
      type: "module",
      position,
      selected: isSelected,
      data: sameData ? old.data : data,
    };
  });
  return next.length === current.length &&
    next.every((node, i) => node === current[i])
    ? current
    : next;
}

export function graphWithPositions(graph: Graph, nodes: Node[]): Graph {
  const positions = new Map(nodes.map((node) => [node.id, node.position]));
  const updated = graph.nodes.map((node, index) => {
    const position = positions.get(node.id);
    const before = node.position || { x: 45 + index * 280, y: 150 };
    // A selection/measurement notification must not materialize display-only
    // fallback positions into the saved graph, including other unmoved nodes.
    return position && (position.x !== before.x || position.y !== before.y)
      ? { ...node, position }
      : node;
  });
  return updated.every((node, i) => node === graph.nodes[i])
    ? graph
    : { ...graph, nodes: updated };
}
