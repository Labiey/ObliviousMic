import type { Graph, GraphNode, Module } from "./graph";
import { useState } from "react";
import { api } from "./api";
import { useLocale } from "./i18n";
import { presetErrorKey, type ParameterPreset } from "./parameter-presets";

export async function upgradeNodePreset(
  node: GraphNode,
  module: Module,
  record?: ParameterPreset,
  pending?: ParameterPreset,
): Promise<ParameterPreset> {
  if (!node.preset_id || node.type !== module.manifest.module_id)
    throw new Error("preset_link_unavailable");
  // The explicit upgrade can use the stored revision without loading values into the editor.
  const source =
    record ||
    (await api("presets")).presets.find(
      (p: ParameterPreset) =>
        p.module_id === node.type && p.preset_id === node.preset_id,
    );
  if (!source || source.preset_id !== node.preset_id)
    throw new Error("preset_link_unavailable");
  return api(`modules/${node.type}/presets/${node.preset_id}/upgrade`, "POST", {
    expected_revision: source.revision,
    version: module.manifest.module_version,
    ...(pending ? { settings: pending.settings } : {}),
  });
}

export function upgradeNodeVersion(
  graph: Graph,
  id: string,
  module: Module,
  settings: Record<string, unknown>,
  presetId?: string,
): Graph {
  const node = graph.nodes.find((n) => n.id === id);
  if (!node || node.type !== module.manifest.module_id)
    throw new Error("preset_link_unavailable");
  return {
    ...graph,
    nodes: graph.nodes.map((n) =>
      n.id === id
        ? {
            ...n,
            module_version: module.manifest.module_version,
            settings: structuredClone(settings),
            ...(presetId ? { preset_id: presetId } : {}),
          }
        : n,
    ),
  };
}

export function nodeVersionMatches(node: GraphNode, module: Module): boolean {
  const saved = node.module_version,
    current = module.manifest.module_version;
  return !saved || saved === current;
}

export function NodeVersionNotice({
  node,
  module,
  upgrade,
  busy,
}: {
  node: GraphNode;
  module: Module;
  upgrade: () => Promise<unknown> | void;
  busy: boolean;
}) {
  const { t } = useLocale();
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  if (nodeVersionMatches(node, module)) return null;
  return (
    <div className="notice" role="status">
      <p>
        {t("nodeVersionMismatch", {
          node: node.id,
          current: node.module_version,
          installed: module.manifest.module_version,
        })}
      </p>
      <button
        className="secondary"
        disabled={busy || pending}
        onClick={async () => {
          setError("");
          setPending(true);
          try {
            await upgrade();
          } catch (e) {
            setError(t(presetErrorKey(e) || "nodeUpgradeFailed"));
          } finally {
            setPending(false);
          }
        }}
      >
        {t("upgradeNodeVersion", { version: module.manifest.module_version })}
      </button>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </div>
  );
}
