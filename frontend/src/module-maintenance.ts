import type { Graph, Module } from "./graph";
import type { CatalogEntry } from "./catalog-presentation";
import { catalogInstallState, compareVersions } from "./catalog-state";

export type MaintenanceRow = {
  module_id: string;
  version?: string;
  reason?: string;
};
export type MaintenanceResult = {
  updated?: MaintenanceRow[];
  unchanged?: MaintenanceRow[];
  removed?: MaintenanceRow[];
  skipped: MaintenanceRow[];
  failed: MaintenanceRow[];
};

export function availableModuleUpdates(
  entries: CatalogEntry[],
  packages: Record<string, any>[],
) {
  return entries.filter((entry) => {
    if (!entry.compatible) return false;
    const state = catalogInstallState(entry, packages);
    return (
      state.status === "update" ||
      (state.status === "installed" &&
        state.installedVersion === entry.version &&
        packages.some(
          (p) =>
            p.module_id === entry.module_id &&
            p.active &&
            p.version !== entry.version,
        ))
    );
  });
}

export function olderModulePackages(packages: Record<string, any>[]) {
  return packages.filter((p) =>
    packages.some(
      (other) =>
        other.module_id === p.module_id &&
        compareVersions(other.version, p.version) > 0,
    ),
  );
}

export function protectedModuleVersions(graph: Graph, modules: Module[]) {
  const versions = new Map<string, MaintenanceRow>();
  for (const node of graph.nodes) {
    const version =
      node.module_version ||
      modules.find((m) => m.manifest.module_id === node.type)?.manifest
        .module_version;
    if (version)
      versions.set(node.type + ":" + version, {
        module_id: node.type,
        version,
      });
  }
  return [...versions.values()];
}

export const maintenanceReasons: Record<string, string> = {
  active: "moduleCleanupActive",
  referenced: "moduleCleanupReferenced",
  busy: "moduleMaintenanceBusy",
  no_source: "moduleUpdateNoSource",
  newer_installed: "moduleUpdateNewerInstalled",
  incompatible: "incompatibleFramework",
  package_conflict: "differentModulePackage",
};
