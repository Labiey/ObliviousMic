import type { Graph, GraphNode, Property, Schema } from "./graph";
import { defaults } from "./graph";
import { numericFieldInvalid, visibleSchema } from "./module-configuration";
import type { ParameterPreset } from "./parameter-presets";
import type { Configuration } from "./types";

type Values = Record<string, unknown>;
export type SaveTarget =
  | { kind: "graph" }
  | { kind: "preset"; preset_id: string; name: string; revision: number };
export type WorkbenchPreset = {
  preset_id: string;
  name: string;
  revision: number;
  compatible: boolean;
  switchable: boolean;
  settings: Values;
};
export type LiveNode = {
  id: string;
  module_id: string;
  module_version: string;
  name?: string | null;
  display_names?: Record<string, string> | null;
  group: "audio" | "speech";
  parameter_revision: number;
  pending: boolean;
  settings_schema: Schema;
  settings: Values;
  saved_settings: Values;
  unsaved_secrets?: string[];
  save_target: SaveTarget | null;
  preset_selection?: {
    options: WorkbenchPreset[];
    running_id: string | null;
    temporary: WorkbenchPreset | null;
    saved_id?: string | null;
  };
  temporary: string[];
};
export type WorkbenchSnapshot = {
  session_id: string;
  graph_id: string;
  configuration_revision: number;
  nodes: LiveNode[];
};
export type WorkbenchSave = {
  session_id: string;
  configuration_revision: number;
  changes: {
    node_id: string;
    change: Values;
    preset_id?: string;
    preset_revision?: number;
  }[];
};
export type WorkbenchSaved = {
  configuration: Configuration;
  saved_presets: ParameterPreset[];
  unsaved_secrets?: Record<string, string[]>;
};
export type WorkbenchChannel = {
  node: LiveNode;
  values: Values;
  applied: Values;
  saved: Values;
  preset?: WorkbenchPreset;
  presetPending?: boolean;
  edited: Set<string>;
  revision: number;
  waiting: boolean;
  error?: string;
};

export function sameValue(a: unknown, b: unknown) {
  return Object.is(a, b) || JSON.stringify(a) === JSON.stringify(b);
}

export function channelFromNode(
  node: LiveNode,
  previous?: WorkbenchChannel,
): WorkbenchChannel {
  const applied = { ...defaults(node.settings_schema), ...node.settings };
  const selection = node.preset_selection;
  const staged = previous?.presetPending
    ? selection?.options.find(
        (table) =>
          table.switchable &&
          table.preset_id === previous.preset?.preset_id &&
          table.revision === previous.preset?.revision,
      )
    : undefined;
  const temporary = selection?.temporary ?? undefined;
  const preset =
    staged ??
    selection?.options.find(
      (table) => table.switchable && table.preset_id === temporary?.preset_id,
    ) ??
    temporary;
  const edited = new Set(staged ? [] : node.temporary);
  const values = staged
    ? { ...defaults(node.settings_schema), ...staged.settings }
    : { ...applied };
  if (
    previous &&
    previous.preset?.preset_id === preset?.preset_id &&
    previous.preset?.revision === preset?.revision
  ) {
    for (const key of previous.edited) {
      edited.add(key);
      values[key] = previous.values[key];
    }
  }
  return {
    node,
    values,
    applied,
    saved:
      node.save_target || node.unsaved_secrets !== undefined
        ? node.saved_settings
        : applied,
    preset,
    presetPending: !!staged,
    edited,
    revision: node.parameter_revision + Number(node.pending),
    waiting: node.pending,
  };
}

export function chooseWorkbenchPreset(
  channel: WorkbenchChannel,
  preset: WorkbenchPreset,
): WorkbenchChannel {
  return {
    ...channel,
    preset,
    presetPending: true,
    values: { ...defaults(channel.node.settings_schema), ...preset.settings },
    edited: new Set(),
    error: undefined,
  };
}

export function visibleHotSchema(channel: WorkbenchChannel) {
  return visibleSchema(channel.node.settings_schema, channel.values);
}

export function channelChanges(channel: WorkbenchChannel, baseline: Values) {
  return Object.fromEntries(
    Object.keys(visibleHotSchema(channel).properties)
      .filter(
        (key) =>
          channel.edited.has(key) &&
          !sameValue(channel.values[key], baseline[key]),
      )
      .map((key) => [key, channel.values[key]]),
  );
}

export function hasUnsavedWorkbenchChanges(channel: WorkbenchChannel) {
  const { node, preset, values, saved, edited, presetPending } = channel;
  const selection = node.preset_selection;
  if (
    selection &&
    (preset?.preset_id ?? selection.running_id) !==
      (selection.saved_id === undefined
        ? selection.running_id
        : selection.saved_id)
  )
    return true;
  return Object.entries(node.settings_schema.properties ?? {}).some(
    ([key, property]) => {
      if (!property.secret || edited.has(key))
        return !sameValue(values[key], saved[key]);
      return !presetPending && !!node.unsaved_secrets?.includes(key);
    },
  );
}

export function invalidValue(property: Property, value: unknown) {
  if (
    property.enum &&
    !property.enum.some((option) => sameValue(option, value))
  )
    return true;
  if (property.type === "array") return !Array.isArray(value);
  if (property.type === "object")
    return value === null || typeof value !== "object" || Array.isArray(value);
  if (numericFieldInvalid(property, value)) return true;
  if (typeof value !== "number" || !property.multipleOf) return false;
  const steps = value / property.multipleOf;
  return Math.abs(steps - Math.round(steps)) > 1e-8;
}

export function rebaseParameterValues(
  local: Values,
  before: Values,
  after: Values,
) {
  const merged = { ...local };
  for (const key of Object.keys(after)) {
    if (
      !sameValue(before[key], after[key]) &&
      sameValue(local[key], before[key])
    )
      merged[key] = after[key];
  }
  return merged;
}

function sameNode(a: GraphNode, b: GraphNode) {
  return a.type === b.type && a.module_version === b.module_version;
}

export function rebaseGraphParameters(
  local: Graph,
  before: Graph,
  saved: Graph,
) {
  if (local.graph_id !== saved.graph_id) return local;
  const previous = new Map(before.nodes.map((node) => [node.id, node]));
  const updated = new Map(saved.nodes.map((node) => [node.id, node]));
  return {
    ...local,
    nodes: local.nodes.map((node) => {
      const old = previous.get(node.id);
      const next = updated.get(node.id);
      if (
        !old ||
        !next ||
        !sameNode(node, old) ||
        !sameNode(next, old) ||
        node.preset_id !== old.preset_id
      )
        return node;
      if (next.preset_id !== old.preset_id) {
        if (
          !old.preset_id &&
          !sameValue(node.settings ?? {}, old.settings ?? {})
        )
          return node;
        return { ...node, preset_id: next.preset_id, settings: next.settings };
      }
      if (sameValue(old.settings, next.settings)) return node;
      return {
        ...node,
        settings: rebaseParameterValues(
          node.settings ?? {},
          old.settings ?? {},
          next.settings ?? {},
        ),
      };
    }),
  };
}
