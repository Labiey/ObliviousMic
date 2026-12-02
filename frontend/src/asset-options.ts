import { useEffect, useState } from "react";
import { api } from "./api";
import type { Module } from "./graph";

export type AssetChoice = {
  sha256: string;
  module_id: string;
  source_model_id: string;
  artifact_kind?: string;
  profile_id?: string;
  profile_name?: string;
};
export type AssetOptions = {
  fields: Record<string, AssetChoice[]>;
  loading?: boolean;
  failed?: boolean;
};

export function useAssetOptions(
  module:
    | (Pick<Module, "actions" | "settings_schema"> & {
        manifest: Pick<Module["manifest"], "module_id" | "module_version">;
      })
    | undefined,
  profileId: string,
  action?: string,
  shared = false,
): AssetOptions {
  const schema = action
    ? module?.actions.find((a) => a.id === action)?.settings_schema
    : module?.settings_schema;
  const enabled = Object.values(schema?.properties || {}).some(
    (p) => p.format === "asset_id",
  );
  const query = new URLSearchParams({
    profile_id: profileId,
    version: module?.manifest.module_version || "",
    ...(action ? { action } : {}),
    ...(shared ? { shared: "true" } : {}),
  });
  const path = `modules/${module?.manifest.module_id || ""}/asset-options?${query}`;
  const [state, setState] = useState<AssetOptions & { path?: string }>({
    fields: {},
  });
  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    // Recheck on catalog refresh too, so initialization and asset removal appear.
    api(path).then(
      (value) => {
        if (!cancelled) setState({ path, fields: value.fields });
      },
      () => {
        if (!cancelled) setState({ path, fields: {}, failed: true });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [enabled, path, module]);
  // Do not flash choices from the previous profile while its request is pending.
  return state.path === path ? state : { fields: {}, loading: enabled };
}
