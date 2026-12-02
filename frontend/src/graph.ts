import type { InstallationHint } from "./module-installation-info";

export type Kind = "audio" | "metadata" | "control";
export type Port = {
  id: string;
  kind: Kind;
  optional?: boolean;
  metadata_schema?: string;
  schema_version?: number;
};
const textContract = {
  metadata_schema: "org.obliviousmic.text.v1",
  schema_version: 1,
};
export type Conditions = Record<string, (string | number | boolean | null)[]>;
export type Property = {
  type?: string;
  title?: string;
  description?: string;
  default?: unknown;
  enum?: (string | number | boolean | null)[];
  enum_labels?: Record<string, string | Record<string, string>>;
  minimum?: number;
  maximum?: number;
  multipleOf?: number;
  unit?: string;
  apply_policy?: string;
  format?: string;
  secret?: boolean;
  private?: boolean;
  advanced?: boolean;
  workbench_control?: "field" | "fader" | "knob";
  ui_step?: number;
  visible_when?: Conditions;
};
export type Schema = {
  properties?: Record<string, Property>;
  required?: string[];
};
export type Action = {
  id: string;
  label: string;
  settings_schema: Schema;
  permissions: string[];
};
export type Module = {
  unavailable?: boolean;
  installation_hint?: InstallationHint;
  publisher?: string;
  default_preset_id?: string;
  manifest: {
    name?: string | null;
    display_names?: Record<string, string>;
    description?: string | null;
    descriptions?: Record<string, string>;
    license?: string;
    module_id: string;
    module_version: string;
    ports: { inputs: Port[]; outputs: Port[] };
    processing: Record<string, unknown>;
  };
  settings_schema: Schema;
  actions: Action[];
  missing_dependencies: string[];
  setup?: {
    settings_bindings?: Record<string, { source: string; id?: string }>;
    artifacts?: string[];
    initialize_action?: string;
    minimum_audio_seconds?: number;
    initialize_when?: Conditions;
    initialization_fields?: string[];
    requirements?: { artifacts?: string[]; when?: Conditions }[];
  };
  readiness?: {
    state: string;
    resources: {
      id: string;
      state: string;
      asset_id?: string;
      license: string;
      local_import?: boolean;
      auto_download: boolean;
    }[];
  };
};
export type GraphNode = {
  id: string;
  type: string;
  module_version?: string;
  preset_id?: string;
  settings?: Record<string, unknown>;
  position?: { x: number; y: number };
};
export type Graph = {
  graph_schema: number;
  graph_id: string;
  revision: number;
  execution?: string;
  nodes: GraphNode[];
  edges: { from: string; to: string }[];
  failure_policy?: string;
  max_input_frames?: number;
};
export const endpointOptions = [
  {
    type: "core.capture",
    direction: "outputs",
    port: "audio",
    kind: "audio",
    label: "captureEndpoint",
  },
  {
    type: "core.file_source",
    direction: "outputs",
    port: "audio",
    kind: "audio",
    label: "fileInputEndpoint",
  },
  {
    type: "core.text_source",
    direction: "outputs",
    port: "text",
    kind: "metadata",
    ...textContract,
    label: "textInputEndpoint",
  },
  {
    type: "core.device_sink",
    direction: "inputs",
    port: "audio",
    kind: "audio",
    label: "playbackEndpoint",
  },
  {
    type: "core.file_sink",
    direction: "inputs",
    port: "audio",
    kind: "audio",
    label: "fileOutputEndpoint",
  },
  {
    type: "core.text_sink",
    direction: "inputs",
    port: "text",
    kind: "metadata",
    ...textContract,
    label: "textOutputEndpoint",
  },
  {
    type: "core.app_capture",
    direction: "outputs",
    port: "audio",
    kind: "audio",
    label: "applicationAudioEndpoint",
  },
  {
    type: "core.soundboard",
    direction: "outputs",
    port: "audio",
    kind: "audio",
    label: "soundboardTitle",
  },
] as const;
export function endpointRole(type: string):
  | {
      direction: "inputs" | "outputs";
      port: string;
      kind: Kind;
      label: string;
      metadata_schema?: string;
      schema_version?: number;
    }
  | undefined {
  if (type === "core.source") return endpointOptions[0];
  if (type === "core.sink") return endpointOptions[3];
  if (type === "core.metadata_source" || type === "core.metadata_sink")
    return {
      direction: type.endsWith("source") ? "outputs" : "inputs",
      port: "metadata",
      kind: "metadata",
      label: "metadata",
    };
  return endpointOptions.find((endpoint) => endpoint.type === type);
}
export const seed: Graph = {
  graph_schema: 1,
  graph_id: "main",
  revision: 1,
  execution: "dag",
  failure_policy: "mute_for_private_route",
  nodes: [
    { id: "capture_1", type: "core.capture" },
    { id: "device_sink_1", type: "core.device_sink" },
  ],
  edges: [{ from: "capture_1.audio", to: "device_sink_1.audio" }],
};
export function ports(
  node: GraphNode,
  modules: Module[],
  direction: "inputs" | "outputs",
): Port[] {
  const endpoint = endpointRole(node.type);
  if (endpoint) {
    const { port, kind, metadata_schema } = endpoint;
    return direction === endpoint.direction
      ? [{ id: port, kind, ...(metadata_schema && textContract) }]
      : [];
  }
  const candidates = modules.filter((m) => m.manifest.module_id === node.type);
  const match = candidates.find(
    (m) =>
      !node.module_version || m.manifest.module_version === node.module_version,
  );
  if (match) return match.manifest.ports[direction];
  // A pinned version missing from the active manifest list is checked by the backend.
  return (candidates[0]?.manifest.ports[direction] || []).map((port) => ({
    ...port,
    metadata_schema: undefined,
    schema_version: undefined,
  }));
}
export function connectionError(
  graph: Graph,
  modules: Module[],
  from: string,
  to: string,
): string | null {
  const [a, ap] = from.split("."),
    [b, bp] = to.split(".");
  const left = graph.nodes.find((n) => n.id === a),
    right = graph.nodes.find((n) => n.id === b);
  if (!left || !right) return "节点不存在";
  const output = ports(left, modules, "outputs").find((p) => p.id === ap),
    input = ports(right, modules, "inputs").find((p) => p.id === bp);
  if (!input || !output) return "端口不存在";
  if (output.kind !== input.kind) return "端口类型不匹配";
  if (
    (output.metadata_schema &&
      input.metadata_schema &&
      output.metadata_schema !== input.metadata_schema) ||
    (output.schema_version &&
      input.schema_version &&
      output.schema_version !== input.schema_version) ||
    (input.metadata_schema && left.type === "core.metadata_source")
  )
    return "端口协议或版本不匹配";
  if (graph.edges.some((e) => e.to === to))
    return "输入端口只允许一个生产者，请使用 Merge";
  const visited = new Set<string>();
  function reaches(current: string): boolean {
    if (current === a) return true;
    if (visited.has(current)) return false;
    visited.add(current);
    return graph.edges
      .filter((e) => e.from.split(".")[0] === current)
      .some((e) => reaches(e.to.split(".")[0]));
  }
  return reaches(b) ? "连线会形成环" : null;
}
export function defaults(schema: Schema): Record<string, unknown> {
  return Object.fromEntries(
    Object.entries(schema.properties || {})
      .filter(([, p]) => p.default !== undefined)
      .map(([key, p]) => [key, p.default]),
  );
}
export function hotChange(
  schema: Schema,
  values: Record<string, unknown>,
): Record<string, unknown> {
  return Object.fromEntries(
    Object.entries(values).filter(
      ([key]) => schema.properties?.[key]?.apply_policy === "hot",
    ),
  );
}
